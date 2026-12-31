package main

import (
	"bytes"
	"errors"
	"fmt"
	"slices"
)

// nodeVer is one version of a node before we know if we keep it.
type nodeVer struct {
	rec
	tags []byte
}

// nodePart is what one blob gives. The first and the last node can continue in the neighbour blobs,
// so all their versions go to the collector, which decides.
type nodePart struct {
	any         bool
	first, last int64
	head, tail  []nodeVer // tail is nil when the blob has one node only
	recs        []rec     // kept versions of the nodes between them
	core        []int64   // nodes that were inside the box at some time
	tagged      []byte    // of these, the ones with tags, written with thing.add
}

type wayPart struct {
	any         bool
	first, last int64
	head, tail  *thing
	things      []byte
	count       int
}

type region struct{ core, outer box }

// decoder holds buffers that one worker uses again for each blob.
type decoder struct {
	raw                             bytes.Buffer
	id, lat, lon, t, cs, vis, kv, x []int64
	tagAt                           []int32
}

const (
	kNode = 1 + iota
	kWay
	kRelation
)

// kinds tells which kinds of things a blob has.
func (k *block) kinds() (has [4]bool, err error) {
	for _, g := range k.groups {
		e := each(g, func(f int, _ uint64, _ []byte) {
			switch f {
			case 2:
				has[kNode] = true
			case 3:
				has[kWay] = true
			case 4:
				has[kRelation] = true
			default:
				err = fmt.Errorf("group with field %d is not supported", f)
			}
		})
		if e != nil {
			err = e
		}
	}
	return
}

// dense reads all nodes of a blob into the buffers.
func (d *decoder) dense(k *block) error {
	d.id, d.lat, d.lon, d.t, d.cs, d.vis, d.kv, d.tagAt = d.id[:0], d.lat[:0], d.lon[:0], d.t[:0], d.cs[:0], d.vis[:0], d.kv[:0], d.tagAt[:0]
	var bad error
	list := func(to *[]int64, b []byte, signed, delta bool) {
		x, err := numbers(b, d.x, signed, delta)
		d.x = x
		if err != nil {
			bad = err
		}
		*to = append(*to, x...)
	}
	for _, g := range k.groups {
		each(g, func(f int, _ uint64, b []byte) {
			if f != 2 {
				return
			}
			at := len(d.id)
			var kv []byte
			e := each(b, func(f int, _ uint64, b []byte) {
				switch f {
				case 1:
					list(&d.id, b, true, true)
				case 5:
					if e := each(b, func(f int, _ uint64, b []byte) {
						switch f {
						case 2:
							list(&d.t, b, true, true)
						case 3:
							list(&d.cs, b, true, true)
						case 6:
							list(&d.vis, b, false, false)
						}
					}); e != nil {
						bad = e
					}
				case 8:
					list(&d.lat, b, true, true)
				case 9:
					list(&d.lon, b, true, true)
				case 10:
					kv = b
				}
			})
			if e != nil {
				bad = e
			}
			n := len(d.id)
			for len(d.vis) < n && len(d.vis) == at {
				d.vis = append(d.vis, slices.Repeat([]int64{1}, n-at)...)
			}
			if len(d.lat) != n || len(d.lon) != n || len(d.t) != n || len(d.cs) != n || len(d.vis) != n {
				bad = errors.New("node lists of different length")
				return
			}
			// Tags: key, value, key, value, 0 for each node. tagAt is the start of each node.
			i := len(d.kv)
			list(&d.kv, kv, false, false)
			for range n - at {
				d.tagAt = append(d.tagAt, int32(i))
				for i < len(d.kv) && d.kv[i] != 0 {
					i += 2
				}
				i++
			}
		})
	}
	return bad
}

func (d *decoder) node(k *block, i int, tags bool) nodeVer {
	s := k.gran / 100
	v := nodeVer{rec: rec{d.id[i], uint32(d.t[i]), uint32(d.cs[i]), int32(d.lat[i] * s), int32(d.lon[i] * s)}}
	if d.vis[i] == 0 {
		v.lat, v.lon = gone, 0
	}
	if tags {
		var p []pair
		for j := int(d.tagAt[i]); j+1 < len(d.kv) && d.kv[j] != 0; j += 2 {
			p = append(p, pair{k.text[d.kv[j]], k.text[d.kv[j+1]]})
		}
		v.tags = tagText(p)
	}
	return v
}

func asThing(vs []nodeVer) *thing {
	x := &thing{id: vs[0].id}
	for _, v := range vs {
		x.vers = append(x.vers, ver{t: v.t, cs: v.cs, alive: v.lat != gone, lat: v.lat, lon: v.lon, tags: v.tags})
	}
	return x
}

// keep decides about one complete node.
func (r region) keep(p *nodePart, vs []nodeVer) {
	outer, core, tagged := false, false, false
	for _, v := range vs {
		outer = outer || v.lat != gone && r.outer.has(v.lon, v.lat)
		core = core || v.lat != gone && r.core.has(v.lon, v.lat)
		tagged = tagged || len(v.tags) > 0
	}
	if outer {
		for _, v := range vs {
			p.recs = append(p.recs, v.rec)
		}
	}
	if core {
		p.core = append(p.core, vs[0].id)
		if tagged {
			p.tagged = asThing(vs).add(p.tagged)
		}
	}
}

func (d *decoder) nodes(k *block, r region) (*nodePart, error) {
	if err := d.dense(k); err != nil {
		return nil, err
	}
	p, n := &nodePart{}, len(d.id)
	if n == 0 {
		return p, nil
	}
	p.any, p.first, p.last = true, d.id[0], d.id[n-1]
	s := k.gran / 100
	for i := 0; i < n; {
		j, in := i, false
		for ; j < n && d.id[j] == d.id[i]; j++ {
			in = in || d.vis[j] != 0 && r.outer.has(int32(d.lon[j]*s), int32(d.lat[j]*s))
		}
		if j < n && d.id[j] < d.id[i] {
			return nil, errors.New("node ids are not in order")
		}
		edge := i == 0 || j == n
		if in || edge {
			vs := make([]nodeVer, 0, j-i)
			for q := i; q < j; q++ {
				vs = append(vs, d.node(k, q, true))
			}
			switch {
			case i == 0:
				p.head = vs
			case j == n:
				p.tail = vs
			default:
				r.keep(p, vs)
			}
		}
		i = j
	}
	return p, nil
}

func parseWay(k *block, b []byte, tags bool, refs []int64) (int64, ver, []int64, error) {
	var id int64
	var ks, vs []int64
	v := ver{alive: true}
	var bad error
	list := func(b, _ []byte) []int64 {
		x, err := numbers(b, nil, false, false)
		if err != nil {
			bad = err
		}
		return x
	}
	refs = refs[:0]
	err := each(b, func(f int, n uint64, b []byte) {
		switch f {
		case 1:
			id = int64(n)
		case 2:
			if tags {
				ks = list(b, nil)
			}
		case 3:
			if tags {
				vs = list(b, nil)
			}
		case 4:
			if e := each(b, func(f int, n uint64, _ []byte) {
				switch f {
				case 2:
					v.t = uint32(n)
				case 3:
					v.cs = uint32(n)
				case 6:
					v.alive = n != 0
				}
			}); e != nil {
				bad = e
			}
		case 8:
			var e error
			if refs, e = numbers(b, refs, true, true); e != nil {
				bad = e
			}
		}
	})
	if err == nil {
		err = bad
	}
	if len(ks) != len(vs) {
		err = errShort
	}
	if tags && err == nil {
		p := make([]pair, len(ks))
		for i := range ks {
			p[i] = pair{k.text[ks[i]], k.text[vs[i]]}
		}
		v.tags = tagText(p)
		v.refs = slices.Clone(refs)
	}
	return id, v, refs, err
}

func touches(refs []int64, in bitmap) bool {
	for _, r := range refs {
		if in.has(r) {
			return true
		}
	}
	return false
}

func (x *thing) touches(in bitmap) bool {
	for i := range x.vers {
		if touches(x.vers[i].refs, in) {
			return true
		}
	}
	return false
}

// ways gives the ways that used a node of the box in at least one version.
func (d *decoder) ways(k *block, in bitmap) (*wayPart, error) {
	var msgs [][]byte
	for _, g := range k.groups {
		each(g, func(f int, _ uint64, b []byte) {
			if f == 3 {
				msgs = append(msgs, b)
			}
		})
	}
	p := &wayPart{}
	if len(msgs) == 0 {
		return p, nil
	}
	ids, hit := make([]int64, len(msgs)), make([]bool, len(msgs))
	for i, m := range msgs {
		var err error
		if ids[i], _, d.x, err = parseWay(k, m, false, d.x); err != nil {
			return nil, err
		}
		hit[i] = touches(d.x, in)
	}
	n := len(ids)
	p.any, p.first, p.last = true, ids[0], ids[n-1]
	for i := 0; i < n; {
		j, in := i, false
		for ; j < n && ids[j] == ids[i]; j++ {
			in = in || hit[j]
		}
		if j < n && ids[j] < ids[i] {
			return nil, errors.New("way ids are not in order")
		}
		if in || i == 0 || j == n {
			x := &thing{id: ids[i]}
			for q := i; q < j; q++ {
				_, v, _, err := parseWay(k, msgs[q], true, d.x)
				if err != nil {
					return nil, err
				}
				x.vers = append(x.vers, v)
			}
			switch {
			case i == 0:
				p.head = x
			case j == n:
				p.tail = x
			default:
				p.things = x.add(p.things)
				p.count++
			}
		}
		i = j
	}
	return p, nil
}
