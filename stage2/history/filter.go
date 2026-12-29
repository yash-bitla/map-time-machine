package main

import (
	"bufio"
	"encoding/binary"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"runtime"
	"sync"
	"syscall"
	"time"
	"unsafe"
)

// The filter reads the history file once, from start to end, and keeps only one region.
//
//	nodes.bin   all versions of the nodes that were in the box or its margin at some time (rec)
//	tagged.bin  the nodes of the box with tags (thing)
//	ways.bin    the ways that used a node of the box at some time (thing)
//	index.bin   position, first id and kind of each blob, to find single nodes again later
//	state.json  the restart point
//
// Nodes come before ways in the file. So when the first way arrives, all nodes of the box are known.
var names = []string{"nodes.bin", "tagged.bin", "ways.bin", "index.bin"}

type state struct {
	Tag    string
	Core   box
	Outer  box
	Next   int64    // where to continue in the history file
	Len    [4]int64 // valid bytes of each output file
	Kind   int
	Last   int64  // last id
	Carry  []byte // the last thing, which can continue in the next blob
	Counts struct{ Blobs, Recs, Core, Ways int64 }
	Done   bool
}

type entry struct{ Off, First, Kind int64 }

type task struct {
	blob
	nodes chan nodeMsg
	ways  chan wayMsg
}
type nodeMsg struct {
	p   *nodePart
	has [4]bool
	err error
}
type wayMsg struct {
	p   *wayPart
	err error
}

type filter struct {
	dir   string
	st    state
	files [4]*os.File
	out   [4]*bufio.Writer
	in    bitmap
	node  []nodeVer // the node that can continue
	way   *thing
	lock  *os.File
	ready chan struct{} // closed when all nodes are known
}

func (f *filter) write(i int, b []byte) error {
	n, err := f.out[i].Write(b)
	f.st.Len[i] += int64(n)
	return err
}

func (f *filter) endNode() error {
	if f.node == nil {
		return nil
	}
	p := &nodePart{}
	region{f.st.Core, f.st.Outer}.keep(p, f.node)
	f.node = nil
	return f.save(p)
}

func (f *filter) save(p *nodePart) error {
	for _, id := range p.core {
		f.in.set(id)
	}
	f.st.Counts.Core += int64(len(p.core))
	f.st.Counts.Recs += int64(len(p.recs))
	return errors.Join(f.write(0, recBytes(p.recs)), f.write(1, p.tagged))
}

func (f *filter) addNodes(p *nodePart) error {
	if p.first < f.st.Last || f.st.Kind > kNode {
		return errors.New("nodes are not in order")
	}
	if f.node != nil && f.node[0].id == p.head[0].id {
		f.node = append(f.node, p.head...)
	} else {
		if err := f.endNode(); err != nil {
			return err
		}
		f.node = p.head
	}
	f.st.Last = p.last
	if p.tail == nil {
		return nil
	}
	err := f.endNode()
	f.node = p.tail
	return errors.Join(err, f.save(p))
}

func (f *filter) endWay() (err error) {
	if f.way != nil && f.way.touches(f.in) {
		f.st.Counts.Ways++
		err = f.write(2, f.way.add(nil))
	}
	f.way = nil
	return
}

func (f *filter) addWays(p *wayPart) error {
	if p.first < f.st.Last {
		return errors.New("ways are not in order")
	}
	if f.way != nil && f.way.id == p.head.id {
		f.way.vers = append(f.way.vers, p.head.vers...)
	} else {
		if err := f.endWay(); err != nil {
			return err
		}
		f.way = p.head
	}
	f.st.Last = p.last
	if p.tail == nil {
		return nil
	}
	err := f.endWay()
	f.way = p.tail
	f.st.Counts.Ways += int64(p.count)
	return errors.Join(err, f.write(2, p.things))
}

func (f *filter) toWays() error {
	if f.st.Kind == kWay {
		return nil
	}
	err := f.endNode()
	f.st.Kind, f.st.Last = kWay, 0
	close(f.ready)
	return err
}

// checkpoint makes the outputs safe first, and then replaces the restart point in one step.
func (f *filter) checkpoint() error {
	for i := range f.out {
		if err := errors.Join(f.out[i].Flush(), f.files[i].Sync()); err != nil {
			return err
		}
	}
	f.st.Carry = nil
	if f.node != nil {
		f.st.Carry = asThing(f.node).add(nil)
	} else if f.way != nil {
		f.st.Carry = f.way.add(nil)
	}
	b, _ := json.Marshal(f.st)
	tmp := filepath.Join(f.dir, "state.tmp")
	t, err := os.Create(tmp)
	if err != nil {
		return err
	}
	_, err = t.Write(b)
	if err = errors.Join(err, t.Sync(), t.Close()); err != nil {
		return err
	}
	return os.Rename(tmp, filepath.Join(f.dir, "state.json"))
}

func loadState(dir string) (st state, err error) {
	b, err := os.ReadFile(filepath.Join(dir, "state.json"))
	if err == nil {
		err = json.Unmarshal(b, &st)
	}
	return
}

// resume opens the outputs, cuts what came after the restart point, and rebuilds the memory.
func (f *filter) resume(tag string, r region) error {
	if err := os.MkdirAll(f.dir, 0o755); err != nil {
		return err
	}
	// Two runs in one folder would damage the files. The system frees the lock when the process ends.
	lock, err := os.OpenFile(filepath.Join(f.dir, "lock"), os.O_CREATE|os.O_RDWR, 0o644)
	if err != nil {
		return err
	}
	if syscall.Flock(int(lock.Fd()), syscall.LOCK_EX|syscall.LOCK_NB) != nil {
		lock.Close()
		return fmt.Errorf("another run uses %s", f.dir)
	}
	f.lock = lock
	st, err := loadState(f.dir)
	if errors.Is(err, os.ErrNotExist) {
		st = state{Tag: tag, Core: r.core, Outer: r.outer, Kind: kNode}
	} else if err != nil {
		return err
	} else if st.Tag != tag || st.Core != r.core || st.Outer != r.outer {
		return fmt.Errorf("%s belongs to another history file or another box", f.dir)
	}
	f.st, f.ready = st, make(chan struct{})
	for i, n := range names {
		if f.files[i], err = os.OpenFile(filepath.Join(f.dir, n), os.O_RDWR|os.O_CREATE, 0o644); err != nil {
			return err
		}
		if x, _ := f.files[i].Stat(); x.Size() < st.Len[i] {
			return fmt.Errorf("%s is shorter than the restart point says", n)
		}
		if err = f.files[i].Truncate(st.Len[i]); err != nil {
			return err
		}
		f.files[i].Seek(st.Len[i], 0)
		f.out[i] = bufio.NewWriterSize(f.files[i], 1<<20)
	}
	if st.Len[0] > 0 {
		t, err := openTable(filepath.Join(f.dir, names[0]))
		if err != nil {
			return err
		}
		for _, r := range t.recs {
			if r.lat != gone && st.Core.has(r.lon, r.lat) {
				f.in.set(r.id)
			}
		}
	}
	if len(st.Carry) > 0 {
		_, n := binary.Uvarint(st.Carry)
		x := parseThing(st.Carry[n:])
		if st.Kind == kWay {
			f.way = &x
		} else {
			for _, v := range x.vers {
				f.node = append(f.node, nodeVer{rec{x.id, v.t, v.cs, v.lat, v.lon}, v.tags})
			}
		}
	}
	if st.Kind == kWay {
		close(f.ready)
	}
	return nil
}

// work decodes one blob. The way half waits until all nodes are known.
func (f *filter) work(d *decoder, t *task) {
	k, has, err := d.open(t.data)
	var np *nodePart
	if err == nil && has[kNode] {
		np, err = d.nodes(k, region{f.st.Core, f.st.Outer})
	}
	t.nodes <- nodeMsg{np, has, err}
	if err != nil || !has[kWay] {
		return
	}
	<-f.ready
	wp, err := d.ways(k, f.in)
	t.ways <- wayMsg{wp, err}
}

func (d *decoder) open(data []byte) (k *block, has [4]bool, err error) {
	raw, err := unpack(data, &d.raw)
	if err == nil {
		if k, err = parseBlock(raw); err == nil {
			has, err = k.kinds()
		}
	}
	return
}

func (f *filter) run(s source, every time.Duration, chunk int64, ahead int) error {
	if f.st.Done {
		return nil
	}
	stop := make(chan struct{})
	defer close(stop)
	in, bad := blobs(s, f.st.Next, s.size(), chunk, ahead, stop)
	workers := runtime.NumCPU()
	todo, order := make(chan *task), make(chan *task, 2*workers)
	go func() {
		defer close(order)
		defer close(todo)
		for b := range in {
			t := &task{b, make(chan nodeMsg, 1), make(chan wayMsg, 1)}
			select {
			case order <- t:
			case <-stop:
				return
			}
			if !t.header {
				select {
				case todo <- t:
				case <-stop:
					return
				}
			}
		}
	}()
	var wg sync.WaitGroup
	for range workers {
		wg.Go(func() {
			var d decoder
			for t := range todo {
				f.work(&d, t)
			}
		})
	}
	began, from, lastSave, lastLog := time.Now(), f.st.Next, time.Now(), time.Now()
	for t := range order {
		if t.header {
			if err := checkHeader(t.data); err != nil {
				return err
			}
			f.st.Next = t.off + t.n
			continue
		}
		m := <-t.nodes
		if m.err != nil {
			return fmt.Errorf("block at %d: %w", t.off, m.err)
		}
		if m.has[kRelation] && !m.has[kNode] && !m.has[kWay] { // relations are the end of the file
			f.st.Done = true
			break
		}
		e := entry{Off: t.off}
		if m.p != nil && m.p.any {
			e.First, e.Kind = m.p.first, kNode
			if err := f.addNodes(m.p); err != nil {
				return fmt.Errorf("block at %d: %w", t.off, err)
			}
		}
		if m.has[kWay] {
			if err := f.toWays(); err != nil {
				return err
			}
			w := <-t.ways
			if w.err != nil {
				return fmt.Errorf("block at %d: %w", t.off, w.err)
			}
			if e.Kind == 0 {
				e.First, e.Kind = w.p.first, kWay
			}
			if err := f.addWays(w.p); err != nil {
				return fmt.Errorf("block at %d: %w", t.off, err)
			}
		}
		if err := f.write(3, unsafe.Slice((*byte)(unsafe.Pointer(&e)), 24)); err != nil {
			return err
		}
		f.st.Counts.Blobs++
		f.st.Next = t.off + t.n
		if time.Since(lastSave) > every {
			if err := f.checkpoint(); err != nil {
				return err
			}
			lastSave = time.Now()
		}
		if time.Since(lastLog) > time.Minute {
			f.log(s, began, from)
			lastLog = time.Now()
		}
	}
	if !f.st.Done {
		select {
		case err := <-bad:
			return err
		default:
		}
		f.st.Done = true
	}
	if err := errors.Join(f.toWays(), f.endWay(), f.checkpoint()); err != nil {
		return err
	}
	f.log(s, began, from)
	return nil
}

func (f *filter) log(s source, began time.Time, from int64) {
	var m runtime.MemStats
	runtime.ReadMemStats(&m)
	sec := time.Since(began).Seconds()
	speed := float64(f.st.Next-from) / sec / 1e6
	c := f.st.Counts
	fmt.Printf("%.1f of %.1f GB, %.1f MB/s, blocks %d, node versions kept %d, nodes in box %d, ways %d, disk %.2f GB, memory %.2f GB\n",
		float64(f.st.Next)/1e9, float64(s.size())/1e9, speed, c.Blobs, c.Recs, c.Core, c.Ways,
		float64(f.st.Len[0]+f.st.Len[1]+f.st.Len[2]+f.st.Len[3])/1e9, float64(m.Sys)/1e9)
}
