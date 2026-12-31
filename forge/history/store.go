package main

import (
	"encoding/binary"
	"math"
	"os"
	"sort"
	"syscall"
	"unsafe"
)

// box is west, south, east, north in units of 1e-7 degrees.
type box [4]int32

func (b box) has(lon, lat int32) bool {
	return lon >= b[0] && lat >= b[1] && lon <= b[2] && lat <= b[3]
}

// grow adds a margin in degrees.
func (b box) grow(m float64) box {
	d := int64(m * 1e7)
	c := func(v, lim int64) int32 { return int32(max(-lim, min(lim, v))) }
	return box{c(int64(b[0])-d, 180e7), c(int64(b[1])-d, 90e7), c(int64(b[2])+d, 180e7), c(int64(b[3])+d, 90e7)}
}

// rec is one version of one node, 24 bytes. The files of recs are in order of id and version.
type rec struct {
	id       int64
	t, cs    uint32 // seconds since 1970, changeset
	lat, lon int32  // lat is gone when the node was deleted
}

const gone = math.MinInt32
const recSize = int(unsafe.Sizeof(rec{}))

func recBytes(r []rec) []byte {
	if len(r) == 0 {
		return nil
	}
	return unsafe.Slice((*byte)(unsafe.Pointer(&r[0])), len(r)*recSize)
}

// bitmap marks the nodes that were inside the box at some time. It uses memory only for ids near kept ids.
type bitmap [][]uint64

func (m *bitmap) set(id int64) {
	p := int(id >> 15)
	for p >= len(*m) {
		*m = append(*m, make([][]uint64, p+1024-len(*m))...)
	}
	if (*m)[p] == nil {
		(*m)[p] = make([]uint64, 512)
	}
	(*m)[p][id>>6&511] |= 1 << (id & 63)
}

func (m bitmap) has(id int64) bool {
	p := id >> 15
	return id >= 0 && p < int64(len(m)) && m[p] != nil && m[p][id>>6&511]&(1<<(id&63)) != 0
}

// table finds all versions of a node in a file of recs. The file stays on disk.
type table struct {
	recs  []rec
	first []int64 // id of every 256th rec
}

func openTable(name string) (*table, error) {
	f, err := os.Open(name)
	if err != nil {
		return nil, err
	}
	defer f.Close()
	st, err := f.Stat()
	if err != nil || st.Size() == 0 {
		return &table{}, err
	}
	b, err := syscall.Mmap(int(f.Fd()), 0, int(st.Size()), syscall.PROT_READ, syscall.MAP_SHARED)
	if err != nil {
		return nil, err
	}
	t := &table{recs: unsafe.Slice((*rec)(unsafe.Pointer(&b[0])), len(b)/recSize)}
	for i := 0; i < len(t.recs); i += 256 {
		t.first = append(t.first, t.recs[i].id)
	}
	return t, nil
}

func (t *table) find(id int64) []rec {
	k := sort.Search(len(t.first), func(i int) bool { return t.first[i] >= id })
	lo, hi := max(0, (k-1)*256), min(len(t.recs), k*256+1)
	i := lo + sort.Search(hi-lo, func(i int) bool { return t.recs[lo+i].id >= id })
	j := i
	for j < len(t.recs) && t.recs[j].id == id {
		j++
	}
	return t.recs[i:j]
}

// ver is one version of a way, or of a node with tags.
type ver struct {
	t, cs    uint32
	alive    bool
	lat, lon int32
	tags     []byte // JSON, empty when there are none
	refs     []int64
}

// thing is one way or node with all its versions.
type thing struct {
	id   int64
	vers []ver
}

func (x *thing) tagged() bool {
	for i := range x.vers {
		if len(x.vers[i].tags) > 0 {
			return true
		}
	}
	return false
}

// add writes a thing: its length, then its fields as varints.
func (x *thing) add(out []byte) []byte {
	b := binary.AppendVarint(nil, x.id)
	b = binary.AppendUvarint(b, uint64(len(x.vers)))
	for _, v := range x.vers {
		b = binary.AppendUvarint(b, uint64(v.t))
		b = binary.AppendUvarint(b, uint64(v.cs))
		if v.alive {
			b = append(b, 1)
		} else {
			b = append(b, 0)
		}
		b = binary.AppendVarint(b, int64(v.lat))
		b = binary.AppendVarint(b, int64(v.lon))
		b = binary.AppendUvarint(b, uint64(len(v.tags)))
		b = append(b, v.tags...)
		b = binary.AppendUvarint(b, uint64(len(v.refs)))
		var last int64
		for _, r := range v.refs {
			b = binary.AppendVarint(b, r-last)
			last = r
		}
	}
	return append(binary.AppendUvarint(out, uint64(len(b))), b...)
}

// parseThing reads what add wrote, without the length.
func parseThing(b []byte) thing {
	u := func() uint64 { v, n := binary.Uvarint(b); b = b[n:]; return v }
	s := func() int64 { v, n := binary.Varint(b); b = b[n:]; return v }
	x := thing{id: s()}
	x.vers = make([]ver, u())
	for i := range x.vers {
		v := &x.vers[i]
		v.t, v.cs = uint32(u()), uint32(u())
		v.alive = b[0] == 1
		b = b[1:]
		v.lat, v.lon = int32(s()), int32(s())
		n := u()
		v.tags, b = b[:n], b[n:]
		v.refs = make([]int64, u())
		var last int64
		for j := range v.refs {
			last += s()
			v.refs[j] = last
		}
	}
	return x
}
