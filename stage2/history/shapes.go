package main

import (
	"bufio"
	"bytes"
	"cmp"
	"encoding/binary"
	"io"
	"math"
	"os"
	"path/filepath"
	"runtime"
	"slices"
	"strings"
	"unsafe"
)

// A way has node numbers and no coordinates. So a way gets a new shape in two cases:
// someone uploads a new version of the way, or someone moves one of its nodes.
//
// One upload session (changeset) can move many nodes with some seconds between them. These moves count
// as one new shape, at the time of the last move. The ohsome API follows the same rule, so our tables agree.
// We read that rule in the source code of ohsome-planet (GPL) on 2026-12-29, and wrote this code ourselves.

const forever = 7952342400 * 1000000 // 2222-01-01, the same end as in stage 1

// row is one state: one thing with one set of tags and one shape, true from t0 until t1 (microseconds).
type row struct {
	way    bool
	kind   byte // 0 point, 1 line, 2 area. The next step changes an area with an invalid outline into a line
	id     int64
	t0, t1 int64
	box    [4]float64
	tags   []byte
	geom   []byte // WKB
}

type point struct{ lon, lat int32 }

func shape(p []point, area bool) (kind byte, b [4]float64, wkb []byte) {
	n := len(p)
	b = [4]float64{math.Inf(1), math.Inf(1), math.Inf(-1), math.Inf(-1)}
	wkb = make([]byte, 0, 13+16*n)
	switch {
	case n == 1:
		wkb = append(wkb, 1, 1, 0, 0, 0)
	case area && n > 3 && p[0] == p[n-1]:
		kind = 2
		wkb = append(wkb, 1, 3, 0, 0, 0, 1, 0, 0, 0)
	default:
		kind = 1
		wkb = append(wkb, 1, 2, 0, 0, 0)
	}
	if n > 1 {
		wkb = binary.LittleEndian.AppendUint32(wkb, uint32(n))
	}
	for _, q := range p {
		x, y := float64(q.lon)/1e7, float64(q.lat)/1e7
		wkb = binary.LittleEndian.AppendUint64(wkb, math.Float64bits(x))
		wkb = binary.LittleEndian.AppendUint64(wkb, math.Float64bits(y))
		b = [4]float64{min(b[0], x), min(b[1], y), max(b[2], x), max(b[3], y)}
	}
	return
}

type list struct {
	all    bool
	except bool
	values string
}

// Which tags make a closed way an area. Source: github.com/tyrasd/osm-polygon-features (CC0).
var areas = map[string]list{
	"highway":  {values: "services,rest_area,escape,elevator"},
	"natural":  {except: true, values: "coastline,cliff,ridge,arete,tree_row"},
	"waterway": {values: "riverbank,dock,boatyard,dam"},
	"barrier":  {values: "city_wall,ditch,hedge,retaining_wall,wall,spikes"},
	"railway":  {values: "station,turntable,roundhouse,platform"},
	"man_made": {except: true, values: "cutline,embankment,pipeline"},
	"power":    {values: "plant,substation,generator,transformer"},
	"aeroway":  {except: true, values: "taxiway"},
}

func init() {
	for _, k := range strings.Fields(`building landuse amenity leisure area boundary place shop tourism historic
		public_transport office building:part military ruins area:highway craft golf indoor`) {
		areas[k] = list{all: true}
	}
}

func isArea(tags []byte, refs []int64) bool {
	if len(refs) < 3 || refs[0] != refs[len(refs)-1] {
		return false
	}
	found := false
	for _, t := range readTags(tags) {
		if string(t.k) == "area" && strings.EqualFold(string(t.v), "no") {
			return false
		}
		if a, ok := areas[string(t.k)]; ok {
			in := slices.Contains(strings.Split(a.values, ","), string(t.v))
			found = found || a.all || in != a.except
		}
	}
	return found
}

// readTags reads what tagText wrote. Escaped text stays escaped, because no name in areas needs it.
func readTags(b []byte) (out []pair) {
	var s [][]byte
	for i := 0; i < len(b); i++ {
		if b[i] != '"' {
			continue
		}
		j := i + 1
		for b[j] != '"' {
			if b[j] == '\\' {
				j++
			}
			j++
		}
		s = append(s, b[i+1:j])
		i = j
	}
	for i := 0; i+1 < len(s); i += 2 {
		out = append(out, pair{s[i], s[i+1]})
	}
	return
}

type rows struct {
	core box
	list []row
}

// add keeps a state that touches the box, and joins it with the state before when nothing changed.
func (o *rows) add(r row) {
	in := func(v int32) float64 { return float64(v) / 1e7 }
	if r.t0 >= r.t1 || r.box[2] < in(o.core[0]) || r.box[3] < in(o.core[1]) || r.box[0] > in(o.core[2]) || r.box[1] > in(o.core[3]) {
		return
	}
	if n := len(o.list); n > 0 {
		l := &o.list[n-1]
		if l.way == r.way && l.id == r.id && l.t1 == r.t0 && bytes.Equal(l.tags, r.tags) && bytes.Equal(l.geom, r.geom) {
			l.t1 = r.t1
			return
		}
	}
	o.list = append(o.list, r)
}

func (o *rows) node(x *thing) {
	for i, v := range x.vers {
		if !v.alive || len(v.tags) == 0 {
			continue
		}
		r := row{id: x.id, t0: int64(v.t) * 1e6, t1: forever, tags: v.tags}
		if i+1 < len(x.vers) {
			r.t1 = int64(x.vers[i+1].t) * 1e6
		}
		_, r.box, r.geom = shape([]point{{v.lon, v.lat}}, false)
		o.add(r)
	}
}

type move struct {
	t, cs uint32
	node  *follow
}

// follow walks through the versions of one node. at is the version that is true now, or -1.
type follow struct {
	vers []rec
	at   int
}

// moved drops the versions of a node that did not change its position, for example a version with new tags only.
func moved(r []rec) []rec {
	same := func(i int) bool { return r[i].lat == r[i-1].lat && r[i].lon == r[i-1].lon }
	for i := 1; i < len(r); i++ {
		if same(i) { // r lies in a read-only file, so copy it
			out := append([]rec(nil), r[:i]...)
			for i++; i < len(r); i++ {
				if !same(i) {
					out = append(out, r[i])
				}
			}
			return out
		}
	}
	return r
}

func (o *rows) way(x *thing, find func(int64) []rec) {
	nodes := map[int64]*follow{}
	var points []point
	var moves []move
	for i, v := range x.vers {
		if !v.alive {
			continue
		}
		end := int64(math.MaxUint32) + 1
		if i+1 < len(x.vers) {
			end = int64(x.vers[i+1].t)
		}
		moves = moves[:0]
		seen := map[*follow]bool{}
		here := make([]*follow, len(v.refs))
		for j, id := range v.refs {
			n := nodes[id]
			if n == nil {
				n = &follow{moved(find(id)), -1}
				nodes[id] = n
			}
			here[j] = n
			if seen[n] {
				continue
			}
			seen[n] = true
			for n.at+1 < len(n.vers) && (n.vers[n.at+1].t <= v.t || n.vers[n.at+1].cs == v.cs) {
				n.at++
			}
			for _, r := range n.vers[n.at+1:] {
				if int64(r.t) >= end {
					break
				}
				moves = append(moves, move{r.t, r.cs, n})
			}
		}
		if len(v.tags) == 0 {
			// Not drawn. The nodes still have to follow the time, because the next version can depend on it.
			for _, m := range moves {
				m.node.at++
			}
			continue
		}
		slices.SortStableFunc(moves, func(a, b move) int { return cmp.Or(cmp.Compare(a.t, b.t), cmp.Compare(a.cs, b.cs)) })
		area := isArea(v.tags, v.refs)
		for t0, m := int64(v.t), 0; ; {
			k, t1 := m, end
			for k < len(moves) && moves[k].cs == moves[m].cs {
				t1 = int64(moves[k].t)
				k++
			}
			points = points[:0]
			for _, n := range here {
				if n.at >= 0 && n.vers[n.at].lat != gone {
					points = append(points, point{n.vers[n.at].lon, n.vers[n.at].lat})
				}
			}
			if len(points) > 0 {
				r := row{way: true, id: x.id, t0: t0 * 1e6, t1: t1 * 1e6, tags: v.tags}
				if t1 > math.MaxUint32 {
					r.t1 = forever
				}
				r.kind, r.box, r.geom = shape(points, area)
				o.add(r)
			}
			if k == m {
				break
			}
			for ; m < k; m++ {
				moves[m].node.at++
			}
			t0 = t1
		}
	}
}

// bytes writes the rows as columns: the number of rows, then for each column its length and its bytes.
// history.py gives these bytes to Arrow without a copy.
func (o *rows) bytes() []byte {
	n := len(o.list)
	flags, kinds := make([]byte, n), make([]byte, n)
	var ints [3][]int64
	var boxes [4][]float64
	for i := range ints {
		ints[i] = make([]int64, n)
	}
	for i := range boxes {
		boxes[i] = make([]float64, n)
	}
	ends := [2][]int32{make([]int32, n+1), make([]int32, n+1)}
	var text [2][]byte
	for i := range o.list {
		r := &o.list[i]
		if r.way {
			flags[i] = 1
		}
		kinds[i] = r.kind
		ints[0][i], ints[1][i], ints[2][i] = r.id, r.t0, r.t1
		for j := range boxes {
			boxes[j][i] = r.box[j]
		}
		text[0], text[1] = append(text[0], r.tags...), append(text[1], r.geom...)
		ends[0][i+1], ends[1][i+1] = int32(len(text[0])), int32(len(text[1]))
	}
	out := binary.LittleEndian.AppendUint64(nil, uint64(n))
	put := func(b []byte) { out = append(binary.LittleEndian.AppendUint64(out, uint64(len(b))), b...) }
	put(flags)
	put(kinds)
	for _, c := range ints {
		put(raw(c))
	}
	for _, c := range boxes {
		put(raw(c))
	}
	for i := range text {
		put(raw(ends[i]))
		put(text[i])
	}
	return out
}

func raw[T any](s []T) []byte {
	if len(s) == 0 {
		return nil
	}
	return unsafe.Slice((*byte)(unsafe.Pointer(&s[0])), len(s)*int(unsafe.Sizeof(s[0])))
}

// things calls f with groups of undecoded things from one of our files.
func things(name string, group int, f func([][]byte) error) error {
	h, err := os.Open(name)
	if err != nil {
		return err
	}
	defer h.Close()
	r := bufio.NewReaderSize(h, 1<<20)
	var g [][]byte
	size := 0
	for {
		n, err := binary.ReadUvarint(r)
		if err == io.EOF {
			if len(g) > 0 {
				return f(g)
			}
			return nil
		}
		b := make([]byte, n)
		if err == nil {
			_, err = io.ReadFull(r, b)
		}
		if err != nil {
			return err
		}
		if g, size = append(g, b), size+len(b); size > group {
			if err = f(g); err != nil {
				return err
			}
			g, size = nil, 0
		}
	}
}

func shapes(dir string, out io.Writer) error {
	st, err := loadState(dir)
	if err != nil {
		return err
	}
	var tabs []*table
	for _, n := range []string{"nodes.bin", "extra.bin"} {
		t, err := openTable(filepath.Join(dir, n))
		if os.IsNotExist(err) {
			continue
		}
		if err != nil {
			return err
		}
		tabs = append(tabs, t)
	}
	find := func(id int64) []rec {
		for _, t := range tabs {
			if r := t.find(id); len(r) > 0 {
				return r
			}
		}
		return nil
	}
	type job struct {
		way bool
		g   [][]byte
		out chan []byte
	}
	todo, order := make(chan job), make(chan job, 2*runtime.NumCPU())
	bad := make(chan error, 1)
	go func() {
		defer close(order)
		defer close(todo)
		for i, n := range []string{"tagged.bin", "ways.bin"} {
			if err := things(filepath.Join(dir, n), 1<<20, func(g [][]byte) error {
				j := job{i == 1, g, make(chan []byte, 1)}
				order <- j
				todo <- j
				return nil
			}); err != nil {
				bad <- err
				return
			}
		}
	}()
	for range runtime.NumCPU() {
		go func() {
			for j := range todo {
				o := rows{core: st.Core}
				for _, b := range j.g {
					x := parseThing(b)
					if j.way {
						o.way(&x, find)
					} else {
						o.node(&x)
					}
				}
				j.out <- o.bytes()
			}
		}()
	}
	for j := range order {
		if _, err := out.Write(<-j.out); err != nil {
			return err
		}
	}
	select {
	case err := <-bad:
		return err
	default:
		return nil
	}
}
