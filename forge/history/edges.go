package main

import (
	"cmp"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"slices"
	"sync"
	"unsafe"
)

// Long ways (borders, railways, coasts) leave the box and also leave the margin. The filter did not keep
// their far nodes. The index knows the block of each node, so we read only these blocks again.
func edges(dir string, s source, limit float64) error {
	st, err := loadState(dir)
	if err != nil {
		return err
	}
	if !st.Done || st.Tag != s.tag() {
		return errors.New("the filter is not complete, or this is another history file")
	}
	tab, err := openTable(filepath.Join(dir, "nodes.bin"))
	if err != nil {
		return err
	}
	want, ways := map[int64]bool{}, 0
	if err := things(filepath.Join(dir, "ways.bin"), 1<<20, func(g [][]byte) error {
		for _, b := range g {
			x, far := parseThing(b), false
			for _, v := range x.vers {
				for _, r := range v.refs {
					if want[r] {
						far = true
					} else if len(tab.find(r)) == 0 {
						want[r], far = true, true
					}
				}
			}
			if far {
				ways++
			}
		}
		return nil
	}); err != nil {
		return err
	}
	b, err := os.ReadFile(filepath.Join(dir, "index.bin"))
	if err != nil {
		return err
	}
	var idx []entry
	if len(b) > 0 {
		idx = unsafe.Slice((*entry)(unsafe.Pointer(&b[0])), len(b)/24)
	}
	var nodes []entry
	for _, e := range idx {
		if e.Kind == kNode {
			nodes = append(nodes, e)
		}
	}
	need := map[int]bool{}
	for id := range want {
		i, _ := slices.BinarySearchFunc(nodes, id+1, func(e entry, id int64) int { return cmp.Compare(e.First, id) })
		for i--; i >= 0; i-- { // the versions of a node can start in the block before
			need[i] = true
			if nodes[i].First < id {
				break
			}
		}
	}
	list := make([]int, 0, len(need))
	var total int64
	for i := range need {
		list = append(list, i)
		total += end(idx, nodes[i], st) - nodes[i].Off
	}
	slices.Sort(list)
	fmt.Printf("%d ways use %d nodes outside the margin, in %d blocks, %.2f GB to read\n", ways, len(want), len(list), float64(total)/1e9)
	if float64(total)/1e9 > limit {
		return fmt.Errorf("more than the limit of %.1f GB, nothing was read. Set -limit to allow it", limit)
	}
	got, errs := make([][]rec, len(list)), make([]error, len(list))
	var wg sync.WaitGroup
	slots := make(chan struct{}, 6)
	for n, i := range list {
		slots <- struct{}{}
		wg.Go(func() {
			defer func() { <-slots }()
			got[n], errs[n] = pickNodes(s, nodes[i].Off, end(idx, nodes[i], st), want)
		})
	}
	wg.Wait()
	if err := errors.Join(errs...); err != nil {
		return err
	}
	all, found := slices.Concat(got...), map[int64]bool{}
	for _, r := range all {
		found[r.id] = true
	}
	fmt.Printf("found %d of %d nodes\n", len(found), len(want))
	tmp := filepath.Join(dir, "extra.tmp")
	if err := os.WriteFile(tmp, recBytes(all), 0o644); err != nil {
		return err
	}
	return os.Rename(tmp, filepath.Join(dir, "extra.bin"))
}

func end(idx []entry, e entry, st state) int64 {
	i, _ := slices.BinarySearchFunc(idx, e.Off+1, func(e entry, off int64) int { return cmp.Compare(e.Off, off) })
	if i < len(idx) {
		return idx[i].Off
	}
	return st.Next
}

func pickNodes(s source, off, end int64, want map[int64]bool) ([]rec, error) {
	b, err := s.read(off, end-off)
	if err != nil {
		return nil, err
	}
	x, n, err := cutBlob(b)
	if err != nil || n == 0 {
		return nil, fmt.Errorf("block at %d: %w", off, cmp.Or(err, errShort))
	}
	var d decoder
	k, _, err := d.open(x.data)
	if err == nil {
		err = d.dense(k)
	}
	var out []rec
	for i := 0; err == nil && i < len(d.id); i++ {
		if want[d.id[i]] {
			out = append(out, d.node(k, i, false).rec)
		}
	}
	return out, err
}
