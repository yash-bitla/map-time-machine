package main

import (
	"bytes"
	"encoding/binary"
	"errors"
	"fmt"
	"io"
	"net/http"
	"os"
	"strings"
	"time"
)

// A source is the history file: on a web server that answers byte ranges, or on disk.
type source interface {
	read(off, n int64) ([]byte, error)
	size() int64
	tag() string // changes when the file changes
}

func open(name string) (source, error) {
	if !strings.HasPrefix(name, "http") {
		f, err := os.Open(name)
		if err != nil {
			return nil, err
		}
		st, err := f.Stat()
		return &disk{f, st}, err
	}
	r, err := http.Head(name)
	if err != nil {
		return nil, err
	}
	r.Body.Close()
	if r.StatusCode != 200 || r.Header.Get("ETag") == "" || r.ContentLength <= 0 {
		return nil, fmt.Errorf("%s: %s, no usable size or ETag", name, r.Status)
	}
	return &web{r.Request.URL.String(), r.Header.Get("ETag"), r.ContentLength}, nil
}

type disk struct {
	f  *os.File
	st os.FileInfo
}

func (d *disk) size() int64 { return d.st.Size() }
func (d *disk) tag() string { return fmt.Sprint(d.st.Size(), d.st.ModTime().UnixNano()) }
func (d *disk) read(off, n int64) ([]byte, error) {
	b := make([]byte, min(n, d.size()-off))
	_, err := d.f.ReadAt(b, off)
	return b, err
}

type web struct {
	url, etag string
	n         int64
}

func (w *web) size() int64 { return w.n }
func (w *web) tag() string { return w.etag }

// read keeps what arrived when a connection breaks, and asks only for the rest.
func (w *web) read(off, n int64) ([]byte, error) {
	n = min(n, w.n-off)
	b := make([]byte, n)
	var have int64
	var last error
	for fails := 0; have < n; {
		got, err := w.part(off+have, b[have:])
		have += got
		if errors.Is(err, errChanged) {
			return nil, err
		}
		if err != nil {
			last = err
		}
		if got > 0 {
			fails = 0
		} else if fails++; fails > 60 { // about 30 minutes without a single byte
			return nil, fmt.Errorf("bytes at %d: %w", off+have, last)
		}
		if have < n {
			time.Sleep(min(time.Duration(1<<min(fails, 10))*time.Second/2, 30*time.Second))
		}
	}
	return b, nil
}

var errChanged = errors.New("the file on the server changed")
var client = &http.Client{Transport: &http.Transport{ResponseHeaderTimeout: 30 * time.Second, MaxIdleConnsPerHost: 16}}

func (w *web) part(off int64, b []byte) (int64, error) {
	q, _ := http.NewRequest("GET", w.url, nil)
	q.Header.Set("Range", fmt.Sprintf("bytes=%d-%d", off, off+int64(len(b))-1))
	q.Header.Set("If-Match", w.etag)
	q.Header.Set("User-Agent", "map-history-research/0.1")
	r, err := client.Do(q)
	if err != nil {
		return 0, err
	}
	defer r.Body.Close()
	if r.StatusCode == 412 {
		return 0, errChanged
	}
	if r.StatusCode != 206 {
		return 0, errors.New(r.Status)
	}
	// A connection that hangs is closed, so that the next try can start.
	stall := time.AfterFunc(60*time.Second, func() { r.Body.Close() })
	defer stall.Stop()
	var have int64
	for have < int64(len(b)) {
		k, err := r.Body.Read(b[have:])
		have += int64(k)
		stall.Reset(60 * time.Second)
		if err != nil {
			if err == io.EOF && have == int64(len(b)) {
				err = nil
			}
			return have, err
		}
	}
	return have, nil
}

// A blob is one block of the file: about 2 MB, with things of one kind in order of id.
type blob struct {
	off, n int64 // position and length with the header, in the file
	header bool
	data   []byte
}

// blobs cuts the file from off into blobs, in order. It loads some chunks ahead.
func blobs(s source, off, end int64, chunk int64, ahead int, stop <-chan struct{}) (<-chan blob, <-chan error) {
	type part struct {
		b   []byte
		err error
	}
	parts := make(chan chan part, ahead)
	go func() {
		defer close(parts)
		for o := off; o < end; o += chunk {
			c := make(chan part, 1)
			select {
			case parts <- c:
			case <-stop:
				return
			}
			go func() {
				b, err := s.read(o, min(chunk, end-o))
				c <- part{b, err}
			}()
		}
	}()
	out, bad := make(chan blob), make(chan error, 1)
	go func() {
		defer close(out)
		var buf []byte
		at := off
		for c := range parts {
			p := <-c
			if p.err != nil {
				bad <- p.err
				return
			}
			buf = append(buf, p.b...)
			for {
				b, n, err := cutBlob(buf)
				if err != nil {
					bad <- fmt.Errorf("at %d: %w", at, err)
					return
				}
				if n == 0 {
					break
				}
				b.off, b.n = at, int64(n)
				b.data = bytes.Clone(b.data)
				select {
				case out <- b:
				case <-stop:
					return
				}
				buf, at = buf[n:], at+int64(n)
			}
			buf = bytes.Clone(buf) // frees the chunk
		}
		if len(buf) > 0 {
			bad <- fmt.Errorf("the file ends inside a block at %d", at)
		}
	}()
	return out, bad
}

// cutBlob reads one blob from the start of b. n is 0 when b is too short.
func cutBlob(b []byte) (blob, int, error) {
	if len(b) < 4 {
		return blob{}, 0, nil
	}
	h := int(binary.BigEndian.Uint32(b))
	if h > 64<<10 {
		return blob{}, 0, errors.New("not a block header")
	}
	if len(b) < 4+h {
		return blob{}, 0, nil
	}
	var kind string
	size := -1
	err := each(b[4:4+h], func(f int, v uint64, d []byte) {
		if f == 1 {
			kind = string(d)
		} else if f == 3 {
			size = int(v)
		}
	})
	if err != nil || size < 0 || size > 32<<20 || (kind != "OSMData" && kind != "OSMHeader") {
		return blob{}, 0, errors.New("not a block header")
	}
	n := 4 + h + size
	if len(b) < n {
		return blob{}, 0, nil
	}
	return blob{header: kind == "OSMHeader", data: b[4+h : n]}, n, nil
}

// next finds the first blob at or after off.
func next(s source, off int64) (blob, error) {
	mark := []byte("\x0a\x07OSMData")
	var b []byte
	for i := 0; ; {
		more, err := s.read(off+int64(len(b)), 1<<20)
		if err != nil {
			return blob{}, err
		}
		if len(more) == 0 {
			return blob{}, io.EOF
		}
		b = append(b, more...)
		for {
			j := bytes.Index(b[i:], mark)
			if j < 0 {
				i = max(0, len(b)-len(mark))
				break
			}
			if i+j >= 4 {
				x, n, err := cutBlob(b[i+j-4:])
				if err == nil && n == 0 {
					i += j
					break
				}
				if err == nil {
					x.off, x.n = off+int64(i+j-4), int64(n)
					return x, nil
				}
			}
			i += j + 1
		}
	}
}
