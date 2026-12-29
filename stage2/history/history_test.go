package main

import (
	"bytes"
	"compress/zlib"
	"encoding/binary"
	"fmt"
	"math/rand"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"reflect"
	"slices"
	"strings"
	"testing"
	"time"
)

// ---- a small writer for test files ----

type pbuf []byte

func (p *pbuf) num(f int, v uint64) {
	*p = binary.AppendUvarint(binary.AppendUvarint(*p, uint64(f<<3)), v)
}
func (p *pbuf) data(f int, d []byte) {
	*p = append(binary.AppendUvarint(binary.AppendUvarint(*p, uint64(f<<3|2)), uint64(len(d))), d...)
}

func packed(signed, delta bool, v ...int64) (b []byte) {
	var last int64
	for _, x := range v {
		y := x
		if delta {
			y, last = x-last, x
		}
		if signed {
			b = binary.AppendUvarint(b, uint64(y<<1)^uint64(y>>63))
		} else {
			b = binary.AppendUvarint(b, uint64(y))
		}
	}
	return
}

func frame(kind string, raw []byte) []byte {
	var z bytes.Buffer
	w := zlib.NewWriter(&z)
	w.Write(raw)
	w.Close()
	var b, h pbuf
	b.num(2, uint64(len(raw)))
	b.data(3, z.Bytes())
	h.data(1, []byte(kind))
	h.num(3, uint64(len(b)))
	return append(append(binary.BigEndian.AppendUint32(nil, uint32(len(h))), h...), b...)
}

func head(features ...string) []byte {
	var p pbuf
	for _, f := range features {
		p.data(4, []byte(f))
	}
	return frame("OSMHeader", p)
}

var goodHead = head("OsmSchema-V0.6", "DenseNodes", "HistoricalInformation", "Sort.Type_then_ID")

// one version of a node (refs nil) or a way
type tv struct {
	id       int64
	t, cs    int64
	dead     bool
	lat, lon float64
	tags     string // k=v,k=v
	refs     []int64
}

func dataBlob(way bool, vs []tv) []byte {
	text := []string{"", "secret-user"}
	at := func(s string) int64 {
		i := slices.Index(text, s)
		if i < 0 {
			i = len(text)
			text = append(text, s)
		}
		return int64(i)
	}
	var group pbuf
	vis := func(v tv) int64 {
		if v.dead {
			return 0
		}
		return 1
	}
	if way {
		for _, v := range vs {
			var m, info pbuf
			m.num(1, uint64(v.id))
			var ks, xs []int64
			for _, p := range strings.FieldsFunc(v.tags, func(r rune) bool { return r == ',' }) {
				k, x, _ := strings.Cut(p, "=")
				ks, xs = append(ks, at(k)), append(xs, at(x))
			}
			m.data(2, packed(false, false, ks...))
			m.data(3, packed(false, false, xs...))
			info.num(2, uint64(v.t))
			info.num(3, uint64(v.cs))
			info.num(5, 1)
			info.num(6, uint64(vis(v)))
			m.data(4, info)
			m.data(8, packed(true, true, v.refs...))
			group.data(3, m)
		}
	} else {
		var id, lat, lon, t, cs, vi, user, kv []int64
		for _, v := range vs {
			id, lat, lon = append(id, v.id), append(lat, int64(v.lat*1e7)), append(lon, int64(v.lon*1e7))
			t, cs, vi, user = append(t, v.t), append(cs, v.cs), append(vi, vis(v)), append(user, 1)
			for _, p := range strings.FieldsFunc(v.tags, func(r rune) bool { return r == ',' }) {
				k, x, _ := strings.Cut(p, "=")
				kv = append(kv, at(k), at(x))
			}
			kv = append(kv, 0)
		}
		var d, info pbuf
		d.data(1, packed(true, true, id...))
		info.data(2, packed(true, true, t...))
		info.data(3, packed(true, true, cs...))
		info.data(5, packed(true, true, user...))
		info.data(6, packed(false, false, vi...))
		d.data(5, info)
		d.data(8, packed(true, true, lat...))
		d.data(9, packed(true, true, lon...))
		d.data(10, packed(false, false, kv...))
		group.data(2, d)
	}
	var st, b pbuf
	for _, s := range text {
		st.data(1, []byte(s))
	}
	b.data(1, st)
	b.data(2, group)
	return frame("OSMData", b)
}

func relationBlob() []byte {
	var g, b, r pbuf
	r.num(1, 5)
	g.data(4, r)
	b.data(1, nil)
	b.data(2, g)
	return frame("OSMData", b)
}

// file writes nodes and ways with n versions in each blob, so that things go over the blob ends.
func file(t testing.TB, n int, nodes, ways []tv) string {
	out := slices.Clone(goodHead)
	for c := range slices.Chunk(nodes, n) {
		out = append(out, dataBlob(false, c)...)
	}
	for c := range slices.Chunk(ways, n) {
		out = append(out, dataBlob(true, c)...)
	}
	out = append(out, relationBlob()...)
	name := filepath.Join(t.TempDir(), "h.pbf")
	if err := os.WriteFile(name, out, 0o644); err != nil {
		t.Fatal(err)
	}
	return name
}

var unit = region{box{0, 0, 1e7, 1e7}, box{0, 0, 1e7, 1e7}.grow(1)}

func runFilter(s source, dir string, every time.Duration) error {
	f := &filter{dir: dir}
	err := f.resume(s.tag(), unit)
	if f.lock != nil {
		defer f.lock.Close()
	}
	if err != nil {
		return err
	}
	return f.run(s, every, 1000, 3)
}

func read(t testing.TB, dir, name string) []byte {
	b, err := os.ReadFile(filepath.Join(dir, name))
	if err != nil {
		t.Fatal(err)
	}
	return b
}

func must(t testing.TB, err error) {
	t.Helper()
	if err != nil {
		t.Fatal(err)
	}
}

// ---- the story: a street whose corner moves ----

// states gives short texts "t0-t1 kind points tags" for one way.
func states(t *testing.T, x thing, nodes map[int64][]rec) (out []string) {
	o := rows{core: box{-1e7, -1e7, 9e7, 9e7}}
	o.way(&x, func(id int64) []rec { return nodes[id] })
	for _, r := range o.list {
		end := fmt.Sprint(r.t1 / 1e6)
		if r.t1 == forever {
			end = "now"
		}
		skip := []int{5, 9, 13}[r.kind]
		p := ""
		for g := r.geom[skip:]; len(g) > 0; g = g[16:] {
			var xy [2]float64
			binary.Decode(g[:16], binary.LittleEndian, &xy)
			p += fmt.Sprintf("(%g %g)", xy[0], xy[1])
		}
		if r.kind == 2 {
			p = "area" + p
		}
		out = append(out, fmt.Sprintf("%d-%s %s %s", r.t0/1e6, end, p, r.tags))
	}
	return
}

func at(id int64, t, cs uint32, lon, lat int32) rec { return rec{id, t, cs, lat * 1e7, lon * 1e7} }

func TestShapes(t *testing.T) {
	road := []byte(`{"highway":"path"}`)
	two := []int64{1, 2}
	del := func(id int64, t, cs uint32) rec { return rec{id, t, cs, gone, 0} }
	for name, c := range map[string]struct {
		nodes []rec
		vers  []ver
		want  []string
	}{
		"a node moves, so the way gets a new shape": {
			[]rec{at(1, 10, 1, 0, 0), at(2, 10, 1, 1, 0), at(2, 50, 5, 1, 1)},
			[]ver{{t: 10, cs: 1, alive: true, tags: road, refs: two}},
			[]string{`10-50 (0 0)(1 0) {"highway":"path"}`, `50-now (0 0)(1 1) {"highway":"path"}`}},
		"moves of one changeset are one shape, at the last move": {
			[]rec{at(1, 10, 1, 0, 0), at(1, 50, 5, 0, 1), at(2, 10, 1, 1, 0), at(2, 53, 5, 1, 1)},
			[]ver{{t: 10, cs: 1, alive: true, tags: road, refs: two}},
			[]string{`10-53 (0 0)(1 0) {"highway":"path"}`, `53-now (0 1)(1 1) {"highway":"path"}`}},
		"a node version without a move does not count": {
			[]rec{at(1, 10, 1, 0, 0), at(2, 10, 1, 1, 0), at(2, 50, 5, 1, 1), at(2, 55, 5, 1, 1), at(2, 60, 6, 1, 1)},
			[]ver{{t: 10, cs: 1, alive: true, tags: road, refs: two}},
			[]string{`10-50 (0 0)(1 0) {"highway":"path"}`, `50-now (0 0)(1 1) {"highway":"path"}`}},
		"a node of the same changeset that arrives after the way belongs to the way": {
			[]rec{at(1, 10, 1, 0, 0), at(2, 12, 1, 1, 0)},
			[]ver{{t: 10, cs: 1, alive: true, tags: road, refs: two}},
			[]string{`10-now (0 0)(1 0) {"highway":"path"}`}},
		"deleted and restored": {
			[]rec{at(1, 10, 1, 0, 0), at(2, 10, 1, 1, 0), at(2, 25, 9, 1, 1)},
			[]ver{{t: 10, cs: 1, alive: true, tags: road, refs: two}, {t: 20, cs: 2}, {t: 30, cs: 3, alive: true, tags: road, refs: two}},
			[]string{`10-20 (0 0)(1 0) {"highway":"path"}`, `30-now (0 0)(1 1) {"highway":"path"}`}},
		"the time without tags is not drawn, but moves in it count": {
			[]rec{at(1, 10, 1, 0, 0), at(2, 10, 1, 1, 0), at(2, 25, 9, 1, 1)},
			[]ver{{t: 10, cs: 1, alive: true, refs: two}, {t: 30, cs: 3, alive: true, tags: road, refs: two}},
			[]string{`30-now (0 0)(1 1) {"highway":"path"}`}},
		"a deleted node leaves the shape": {
			[]rec{at(1, 10, 1, 0, 0), at(2, 10, 1, 1, 0), at(3, 10, 1, 2, 0), del(2, 40, 4)},
			[]ver{{t: 10, cs: 1, alive: true, tags: road, refs: []int64{1, 2, 3}}},
			[]string{`10-40 (0 0)(1 0)(2 0) {"highway":"path"}`, `40-now (0 0)(2 0) {"highway":"path"}`}},
		"a version that changes nothing joins the one before": {
			[]rec{at(1, 10, 1, 0, 0), at(2, 10, 1, 1, 0)},
			[]ver{{t: 10, cs: 1, alive: true, tags: road, refs: two}, {t: 20, cs: 2, alive: true, tags: road, refs: two}},
			[]string{`10-now (0 0)(1 0) {"highway":"path"}`}},
		"a closed building is an area": {
			[]rec{at(1, 1, 1, 0, 0), at(2, 1, 1, 1, 0), at(3, 1, 1, 1, 1)},
			[]ver{{t: 10, cs: 1, alive: true, tags: []byte(`{"building":"yes"}`), refs: []int64{1, 2, 3, 1}}},
			[]string{`10-now area(0 0)(1 0)(1 1)(0 0) {"building":"yes"}`}},
	} {
		nodes := map[int64][]rec{}
		for _, r := range c.nodes {
			nodes[r.id] = append(nodes[r.id], r)
		}
		if got := states(t, thing{7, c.vers}, nodes); !reflect.DeepEqual(got, c.want) {
			t.Errorf("%s:\n got %q\nwant %q", name, got, c.want)
		}
	}
}

func TestAreaTags(t *testing.T) {
	loop, open := []int64{1, 2, 3, 1}, []int64{1, 2, 3}
	for tags, want := range map[string]bool{
		`{"building":"yes"}`: true, `{"building":"yes","area":"no"}`: false, `{"highway":"path"}`: false,
		`{"highway":"services"}`: true, `{"natural":"water"}`: true, `{"natural":"coastline"}`: false,
		`{"name":"a \"building\":\"yes\""}`: false, `{"name":"\\","building":"yes"}`: true,
	} {
		if isArea([]byte(tags), loop) != want {
			t.Errorf("%s: want %v", tags, want)
		}
	}
	if isArea([]byte(`{"building":"yes"}`), open) {
		t.Error("an open line is not an area")
	}
}

func TestTagText(t *testing.T) {
	got := string(tagText([]pair{{[]byte("name"), []byte("Café \"A\"\\\n\x01")}, {[]byte("amenity"), []byte("cafe")}}))
	if want := `{"amenity":"cafe","name":"Café \"A\"\\\n\u0001"}`; got != want {
		t.Errorf("got %s want %s", got, want)
	}
}

// ---- the whole filter against a slow and simple one ----

func world(seed int64) (nodes, ways []tv) {
	r := rand.New(rand.NewSource(seed))
	for id := int64(1); id <= 400; id++ {
		lat, lon := r.Float64()*8-3, r.Float64()*8-3
		for v := range 1 + r.Intn(5) {
			n := tv{id: id * 7, t: int64(1000 + v*100 + r.Intn(50)), cs: int64(r.Intn(90)), lat: lat, lon: lon, dead: v > 0 && r.Intn(5) == 0}
			lat, lon = lat+r.Float64()-.5, lon+r.Float64()-.5
			if r.Intn(4) == 0 {
				n.tags = "shop=cafe,name=x"
			}
			nodes = append(nodes, n)
		}
	}
	for id := int64(1); id <= 200; id++ {
		for v := range 1 + r.Intn(6) {
			w := tv{id: id * 3, t: int64(1100 + v*100 + r.Intn(50)), cs: int64(r.Intn(90)), tags: "highway=path", dead: v > 0 && r.Intn(6) == 0}
			if !w.dead {
				for range 1 + r.Intn(6) {
					w.refs = append(w.refs, int64(7*(1+r.Intn(400))))
				}
			}
			ways = append(ways, w)
		}
	}
	return
}

func simple(nodes, ways []tv, r region) (recs []rec, tagged, kept []byte) {
	core := map[int64]bool{}
	group := func(v []tv, f func([]tv)) {
		for len(v) > 0 {
			n := 1
			for n < len(v) && v[n].id == v[0].id {
				n++
			}
			f(v[:n])
			v = v[n:]
		}
	}
	text := func(s string) []byte {
		return []byte(map[string]string{"": "", "shop=cafe,name=x": `{"name":"x","shop":"cafe"}`, "highway=path": `{"highway":"path"}`}[s])
	}
	group(nodes, func(g []tv) {
		out, in, tag := false, false, false
		x := thing{id: g[0].id}
		var rs []rec
		for _, v := range g {
			lat, lon := int32(int64(v.lat*1e7)), int32(int64(v.lon*1e7))
			if v.dead {
				lat, lon = gone, 0
			}
			out = out || !v.dead && r.outer.has(lon, lat)
			in = in || !v.dead && r.core.has(lon, lat)
			tag = tag || v.tags != ""
			rs = append(rs, rec{v.id, uint32(v.t), uint32(v.cs), lat, lon})
			x.vers = append(x.vers, ver{t: uint32(v.t), cs: uint32(v.cs), alive: !v.dead, lat: lat, lon: lon, tags: text(v.tags)})
		}
		if out {
			recs = append(recs, rs...)
		}
		if in {
			core[g[0].id] = true
			if tag {
				tagged = x.add(tagged)
			}
		}
	})
	group(ways, func(g []tv) {
		in, x := false, thing{id: g[0].id}
		for _, v := range g {
			for _, n := range v.refs {
				in = in || core[n]
			}
			x.vers = append(x.vers, ver{t: uint32(v.t), cs: uint32(v.cs), alive: !v.dead, tags: text(v.tags), refs: v.refs})
		}
		if in {
			kept = x.add(kept)
		}
	})
	return
}

func TestFilterEqualsSimpleFilter(t *testing.T) {
	for i, size := range []int{1, 2, 3, 10, 100, 5000} {
		nodes, ways := world(int64(i))
		s, err := open(file(t, size, nodes, ways))
		must(t, err)
		dir := t.TempDir()
		must(t, runFilter(s, dir, time.Hour))
		recs, tagged, kept := simple(nodes, ways, unit)
		if len(recs) == 0 || len(kept) == 0 || len(recs) == len(nodes) {
			t.Fatal("the test world does not test anything")
		}
		if !bytes.Equal(read(t, dir, "nodes.bin"), recBytes(recs)) {
			t.Errorf("%d versions in a block: nodes differ", size)
		}
		if !bytes.Equal(read(t, dir, "tagged.bin"), tagged) {
			t.Errorf("%d versions in a block: nodes with tags differ", size)
		}
		if !bytes.Equal(read(t, dir, "ways.bin"), kept) {
			t.Errorf("%d versions in a block: ways differ", size)
		}
		for _, n := range names {
			if bytes.Contains(read(t, dir, n), []byte("secret-user")) {
				t.Errorf("a user name is in %s", n)
			}
		}
	}
}

// flaky stops with an error after some bytes, like a computer that loses power between two restart points.
type flaky struct {
	source
	left int64
}

func (f *flaky) read(off, n int64) ([]byte, error) {
	if off > f.left {
		return nil, fmt.Errorf("stop")
	}
	return f.source.read(off, n)
}

func TestRestartGivesTheSameBytes(t *testing.T) {
	nodes, ways := world(9)
	s, err := open(file(t, 3, nodes, ways))
	must(t, err)
	whole, parts := t.TempDir(), t.TempDir()
	must(t, runFilter(s, whole, time.Hour))
	stops := 0
	for at := int64(3000); ; at += 7000 {
		err := runFilter(&flaky{s, at}, parts, 0)
		if err == nil {
			break
		}
		stops++
		for _, n := range names { // bytes after the restart point must not survive
			f, _ := os.OpenFile(filepath.Join(parts, n), os.O_APPEND|os.O_WRONLY, 0)
			f.WriteString("half written")
			f.Close()
		}
	}
	if stops < 5 {
		t.Fatalf("only %d stops", stops)
	}
	for _, n := range names {
		if !bytes.Equal(read(t, whole, n), read(t, parts, n)) {
			t.Errorf("%s differs after %d stops", n, stops)
		}
	}
	one, two := &filter{dir: parts}, &filter{dir: parts}
	must(t, one.resume(s.tag(), unit))
	if two.resume(s.tag(), unit) == nil {
		t.Error("a second run in the same folder must be refused")
	}
	one.lock.Close()
	if err := func() error { f := &filter{dir: parts}; return f.resume("other", unit) }(); err == nil {
		t.Error("a folder of another history file must be refused")
	}
}

func TestEdgesFindsAllFarNodes(t *testing.T) {
	nodes, ways := world(4)
	for _, size := range []int{1, 3, 50} {
		s, err := open(file(t, size, nodes, ways))
		must(t, err)
		dir := t.TempDir()
		must(t, runFilter(s, dir, time.Hour))
		must(t, edges(dir, s, 1))
		tab, err := openTable(filepath.Join(dir, "nodes.bin"))
		must(t, err)
		extra, err := openTable(filepath.Join(dir, "extra.bin"))
		must(t, err)
		vers := map[int64]int{}
		for _, n := range nodes {
			vers[n.id]++
		}
		far := 0
		must(t, things(filepath.Join(dir, "ways.bin"), 100, func(g [][]byte) error {
			for _, b := range g {
				for _, v := range parseThing(b).vers {
					for _, r := range v.refs {
						a, b := len(tab.find(r)), len(extra.find(r))
						if a+b != vers[r] || a > 0 && b > 0 {
							t.Fatalf("node %d has %d + %d versions, want %d", r, a, b, vers[r])
						}
						if b > 0 {
							far++
						}
					}
				}
			}
			return nil
		}))
		if far == 0 {
			t.Fatal("no far nodes in the test world")
		}
		if err := edges(dir, s, 0); err == nil {
			t.Error("the limit must stop the read")
		}
	}
}

func TestWebSource(t *testing.T) {
	body := make([]byte, 100000)
	rand.New(rand.NewSource(1)).Read(body)
	calls, tag := 0, `"a"`
	h := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("ETag", tag)
		if calls++; r.Method == "GET" && calls%2 == 0 { // breaks half of the answers in the middle
			w = &short{w, 3000}
			defer func() { panic(http.ErrAbortHandler) }()
		}
		http.ServeContent(w, r, "", time.Time{}, bytes.NewReader(body))
	}))
	defer h.Close()
	h.Config.ErrorLog = nil
	s, err := open(h.URL)
	must(t, err)
	got, err := s.read(500, 20000)
	must(t, err)
	if !bytes.Equal(got, body[500:20500]) {
		t.Error("wrong bytes after broken connections")
	}
	tag = `"b"`
	if _, err = s.read(0, 100); err != errChanged {
		t.Errorf("a changed file must stop the run, got %v", err)
	}
}

type short struct {
	http.ResponseWriter
	left int
}

func (s *short) Write(b []byte) (int, error) {
	n := min(len(b), s.left)
	s.left -= n
	s.ResponseWriter.Write(b[:n])
	s.ResponseWriter.(http.Flusher).Flush()
	if n < len(b) {
		return n, fmt.Errorf("cut")
	}
	return n, nil
}

func TestRefusesOtherFiles(t *testing.T) {
	b, _, _ := cutBlob(head("OsmSchema-V0.6", "DenseNodes"))
	if checkHeader(b.data) == nil {
		t.Error("a file without history must be refused")
	}
	b, _, _ = cutBlob(goodHead)
	must(t, checkHeader(b.data))
	name := file(t, 5, []tv{{id: 9, lat: .5, lon: .5}, {id: 8, lat: .5, lon: .5}}, nil)
	s, _ := open(name)
	if runFilter(s, t.TempDir(), time.Hour) == nil {
		t.Error("a file that is not in order must be refused")
	}
	full, _ := os.ReadFile(name)
	cut := filepath.Join(t.TempDir(), "cut.pbf")
	os.WriteFile(cut, full[:len(full)-60], 0o644)
	s, _ = open(cut)
	if runFilter(s, t.TempDir(), time.Hour) == nil {
		t.Error("a cut-off file must be refused")
	}
}
