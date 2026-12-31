package main

import (
	"bufio"
	"cmp"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"slices"
	"strconv"
	"sync"
)

// peek decodes the first blob at or after off.
type seen struct {
	b           blob
	kind        int
	first, last int64
	err         error
	d           decoder
	k           *block
}

func peek(s source, off int64) *seen {
	x := &seen{}
	if x.b, x.err = next(s, off); x.err != nil {
		return x
	}
	x.decode()
	return x
}

func (x *seen) decode() {
	var has [4]bool
	if x.k, has, x.err = x.d.open(x.b.data); x.err != nil {
		return
	}
	switch {
	case has[kNode]:
		x.kind = kNode
		x.err = x.d.dense(x.k)
		x.first, x.last = x.d.id[0], x.d.id[len(x.d.id)-1]
	case has[kWay]:
		x.kind = kWay
		p, err := x.d.ways(x.k, nil)
		x.first, x.last, x.err = p.first, p.last, err
	default:
		x.kind = kRelation
		x.first, x.last = 1<<62, 1<<62
	}
}

// look reads blocks at n places with equal distance. It shows the order of the file
// and how much of the nodes is in the box, to estimate the size of a full run.
func look(s source, n int, b box, margin float64) error {
	got := make([]*seen, n)
	var wg sync.WaitGroup
	slots := make(chan struct{}, 6)
	r := region{b, b.grow(margin)}
	var kept, tagged, mine [4]int64
	var vers [4]int64
	var mu sync.Mutex
	for i := range got {
		slots <- struct{}{}
		wg.Go(func() {
			defer func() { <-slots }()
			x := peek(s, s.size()/int64(n)*int64(i)+s.size()/int64(2*n))
			got[i] = x
			if x.err != nil || x.kind != kNode {
				x.d, x.k, x.b.data = decoder{}, nil, nil
				return
			}
			p, err := x.d.nodes(x.k, r)
			x.err = err
			mu.Lock()
			kept[0] += int64(len(p.recs))
			tagged[0] += int64(len(p.tagged))
			mine[0] += x.b.n
			vers[0] += int64(len(x.d.id))
			mu.Unlock()
			x.d, x.k, x.b.data = decoder{}, nil, nil
		})
	}
	wg.Wait()
	names := []string{"?", "node", "way", "relation"}
	var last *seen
	for i, x := range got {
		if x.err != nil {
			return fmt.Errorf("place %d: %w", i, x.err)
		}
		if last != nil && (x.kind < last.kind || x.kind == last.kind && x.first < last.first) {
			return fmt.Errorf("the file is not in order at %d", x.b.off)
		}
		if last == nil || last.kind != x.kind {
			if last != nil {
				fmt.Printf("%s blocks seen up to %.1f GB, last id there %d\n", names[last.kind], float64(last.b.off)/1e9, last.last)
			}
			fmt.Printf("%s blocks seen from %.1f GB, first id there %d\n", names[x.kind], float64(x.b.off)/1e9, x.first)
		}
		last = x
	}
	fmt.Printf("node blocks read: %.1f MB, %d node versions, %d kept (%.3f%%), %d bytes of nodes with tags\n",
		float64(mine[0])/1e6, vers[0], kept[0], 100*float64(kept[0])/float64(max(1, vers[0])), tagged[0])
	return nil
}

// finder finds the block of an id with few reads. It remembers every place that it read.
type finder struct {
	s    source
	seen []*seen // in file order
}

func (f *finder) find(kind int, id int64) (*seen, error) {
	for {
		lo, hi := int64(0), f.s.size()
		var a, b *seen
		for _, x := range f.seen {
			if x.kind < kind || x.kind == kind && x.first < id {
				a, lo = x, x.b.off+x.b.n
			} else {
				b, hi = x, x.b.off
				break
			}
		}
		if a != nil && a.kind == kind && a.last >= id {
			return a, nil
		}
		if lo >= hi {
			return b, nil // the id starts exactly at b, or is not in the file
		}
		at := lo
		if hi-lo > 12<<20 {
			at = lo + (hi-lo)/2
			if a != nil && b != nil && a.kind == kind && b.kind == kind {
				share := float64(id-a.last) / float64(max(1, b.first-a.last))
				at = lo + int64(share*float64(hi-lo)) - 3<<20
				at = max(lo, min(at, hi-8<<20))
			}
		}
		x := peek(f.s, at)
		if x.err != nil {
			return nil, x.err
		}
		if x.b.off >= hi { // nothing between, so read from the start of the gap
			if x = peek(f.s, lo); x.err != nil {
				return nil, x.err
			}
			if x.b.off >= hi {
				return b, nil
			}
		}
		x.d, x.k = decoder{}, nil
		f.seen = append(f.seen, x)
		slices.SortFunc(f.seen, func(a, b *seen) int { return cmp.Compare(a.b.off, b.b.off) })
	}
}

// pick makes a small but real history file: the blocks with the given ways, and the blocks with their nodes.
// It takes the node blocks with the most needed nodes first, until the budget is used.
func pick(s source, list, out string, budget float64) error {
	h, err := os.Open(list)
	if err != nil {
		return err
	}
	var ids []int64
	for c := bufio.NewScanner(h); c.Scan(); {
		v, err := strconv.ParseInt(c.Text(), 10, 64)
		if err != nil {
			return err
		}
		ids = append(ids, v)
	}
	slices.Sort(ids)
	f := &finder{s: s}
	take := map[int64]blob{}
	uses := map[int64]int{}
	for _, id := range ids {
		x, err := f.find(kWay, id)
		if err != nil {
			return err
		}
		if _, ok := take[x.b.off]; ok {
			continue
		}
		take[x.b.off] = x.b
		var d decoder
		k, _, err := d.open(x.b.data)
		if err != nil {
			return err
		}
		n := 0
		for _, g := range k.groups {
			each(g, func(q int, _ uint64, b []byte) {
				if q != 3 {
					return
				}
				var id int64
				id, _, d.x, _ = parseWay(k, b, false, d.x)
				if _, ok := slices.BinarySearch(ids, id); ok {
					n++
					for _, r := range d.x {
						uses[r]++
					}
				}
			})
		}
		fmt.Printf("way block at %.2f GB, ids %d to %d, %d wanted versions\n", float64(x.b.off)/1e9, x.first, x.last, n)
	}
	refs := make([]int64, 0, len(uses))
	for r := range uses {
		refs = append(refs, r)
	}
	slices.Sort(refs)
	// Blocks have about 100,000 versions, so ids that are near each other share a block. Densest groups first.
	type run struct{ a, n int }
	var runs []run
	for i, r := range refs {
		if i == 0 || r-refs[i-1] > 5000 {
			runs = append(runs, run{a: i})
		}
		runs[len(runs)-1].n++
	}
	slices.SortFunc(runs, func(a, b run) int { return b.n - a.n })
	fmt.Printf("%d nodes needed, in %d groups\n", len(refs), len(runs))
	var used int64
	have := 0
	for _, r := range runs {
		if float64(used)/1e9 > budget {
			break
		}
		for i := r.a; i < r.a+r.n; {
			x, err := f.find(kNode, refs[i])
			if err != nil {
				return err
			}
			if _, ok := take[x.b.off]; !ok {
				take[x.b.off] = x.b
				used += x.b.n
			}
			j := i
			for j < r.a+r.n && refs[j] <= x.last {
				j++
			}
			have += j - i
			i = max(j, i+1)
		}
	}
	fmt.Printf("%d node blocks, %.0f MB, about %d of %d nodes\n", len(take), float64(used)/1e6, have, len(refs))
	w, err := os.Create(out)
	if err != nil {
		return err
	}
	head, err := s.read(0, 1<<16)
	if err != nil {
		return err
	}
	_, n, err := cutBlob(head)
	if err != nil {
		return err
	}
	w.Write(head[:n])
	offs := make([]int64, 0, len(take))
	for o := range take {
		offs = append(offs, o)
	}
	slices.Sort(offs)
	for _, o := range offs {
		b, err := s.read(o, take[o].n) // the original bytes, with the header
		if err != nil {
			return err
		}
		if _, err = w.Write(b); err != nil {
			return err
		}
	}
	return errors.Join(w.Close())
}

// whole prints the ids of the ways that a file from pick has completely: all versions of the way and of all its nodes.
// The first and last thing of a block can miss versions, because pick does not take every neighbour block.
func whole(dir string, s source) error {
	edge := [4]map[int64]bool{kNode: {}, kWay: {}, kRelation: {}}
	stop := make(chan struct{})
	defer close(stop)
	in, bad := blobs(s, 0, s.size(), 16<<20, 2, stop)
	for b := range in {
		if b.header {
			continue
		}
		x := &seen{b: b}
		if x.decode(); x.err != nil {
			return x.err
		}
		edge[x.kind][x.first], edge[x.kind][x.last] = true, true
	}
	select {
	case err := <-bad:
		return err
	default:
	}
	tab, err := openTable(filepath.Join(dir, "nodes.bin"))
	if err != nil {
		return err
	}
	extra, err := openTable(filepath.Join(dir, "extra.bin"))
	if err != nil {
		return err
	}
	return things(filepath.Join(dir, "ways.bin"), 1<<20, func(g [][]byte) error {
		for _, b := range g {
			x := parseThing(b)
			ok := !edge[kWay][x.id]
			for _, v := range x.vers {
				for _, r := range v.refs {
					ok = ok && !edge[kNode][r] && len(tab.find(r))+len(extra.find(r)) > 0
				}
			}
			if ok {
				fmt.Println(x.id)
			}
		}
		return nil
	})
}
