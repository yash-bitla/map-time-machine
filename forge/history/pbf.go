package main

import (
	"bytes"
	"compress/zlib"
	"errors"
	"fmt"
	"io"
	"slices"
	"sync"
	"unicode/utf8"
)

// A small reader for the OSM PBF format: https://wiki.openstreetmap.org/wiki/PBF_Format
// It never reads the user fields, so user names and user ids cannot reach our files.

var errShort = errors.New("bad protobuf data")

func varint(b []byte) (uint64, int) {
	var v uint64
	for i := 0; i < len(b) && i < 10; i++ {
		v |= uint64(b[i]&127) << (7 * i)
		if b[i] < 128 {
			return v, i + 1
		}
	}
	return 0, 0
}

func zigzag(v uint64) int64 { return int64(v>>1) ^ -int64(v&1) }

// each calls f for every field: v for numbers, d for bytes.
func each(b []byte, f func(field int, v uint64, d []byte)) error {
	for len(b) > 0 {
		k, n := varint(b)
		if n == 0 {
			return errShort
		}
		b = b[n:]
		switch k & 7 {
		case 0:
			v, n := varint(b)
			if n == 0 {
				return errShort
			}
			b = b[n:]
			f(int(k>>3), v, nil)
		case 2:
			l, n := varint(b)
			if n == 0 || uint64(len(b)-n) < l {
				return errShort
			}
			f(int(k>>3), 0, b[n:n+int(l)])
			b = b[n+int(l):]
		default:
			return errShort
		}
	}
	return nil
}

// Lists of numbers, packed. delta adds each number to the one before.
func numbers(d []byte, out []int64, signed, delta bool) ([]int64, error) {
	out = out[:0]
	var sum int64
	for len(d) > 0 {
		v, n := varint(d)
		if n == 0 {
			return out, errShort
		}
		d = d[n:]
		x := int64(v)
		if signed {
			x = zigzag(v)
		}
		if delta {
			sum += x
			x = sum
		}
		out = append(out, x)
	}
	return out, nil
}

var raws = sync.Pool{New: func() any { return new(bytes.Buffer) }}

func unpack(data []byte, buf *bytes.Buffer) ([]byte, error) {
	var raw, z []byte
	size, other := 0, 0
	if err := each(data, func(f int, v uint64, d []byte) {
		switch f {
		case 1:
			raw = d
		case 2:
			size = int(v)
		case 3:
			z = d
		default:
			other = f
		}
	}); err != nil {
		return nil, err
	}
	if raw != nil {
		return raw, nil
	}
	if z == nil {
		return nil, fmt.Errorf("compression %d is not supported", other)
	}
	r, err := zlib.NewReader(bytes.NewReader(z))
	if err != nil {
		return nil, err
	}
	buf.Reset()
	buf.Grow(size + 512)
	if _, err = io.Copy(buf, r); err != nil { // also checks the checksum of the blob
		return nil, err
	}
	if buf.Len() != size {
		return nil, errShort
	}
	return buf.Bytes(), nil
}

// checkHeader refuses a file that a single pass cannot handle.
func checkHeader(data []byte) error {
	b, err := unpack(data, new(bytes.Buffer))
	if err != nil {
		return err
	}
	var have []string
	err = each(b, func(f int, _ uint64, d []byte) {
		if f == 4 || f == 5 {
			have = append(have, string(d))
		}
	})
	for _, x := range []string{"HistoricalInformation", "Sort.Type_then_ID"} {
		if !slices.Contains(have, x) {
			return fmt.Errorf("the file does not have %q", x)
		}
	}
	return err
}

type block struct {
	text   [][]byte
	groups [][]byte
	gran   int64
	olat   int64
	olon   int64
	dgran  int64
}

func parseBlock(b []byte) (*block, error) {
	k := &block{gran: 100, dgran: 1000}
	var bad error
	err := each(b, func(f int, v uint64, d []byte) {
		switch f {
		case 1:
			bad = each(d, func(f int, _ uint64, d []byte) {
				if f == 1 {
					k.text = append(k.text, d)
				}
			})
		case 2:
			k.groups = append(k.groups, d)
		case 17:
			k.gran = int64(v)
		case 18:
			k.dgran = int64(v)
		case 19:
			k.olat = int64(v)
		case 20:
			k.olon = int64(v)
		}
	})
	if err == nil {
		err = bad
	}
	if err == nil && (k.gran%100 != 0 || k.olat != 0 || k.olon != 0 || k.dgran != 1000) {
		err = errors.New("unusual coordinate or date units") // the planet file uses the defaults
	}
	return k, err
}

type pair struct{ k, v []byte }

// tagText writes tags as JSON with sorted keys, the same text as in dig/clean.py.
func tagText(p []pair) []byte {
	if len(p) == 0 {
		return nil
	}
	slices.SortFunc(p, func(a, b pair) int { return bytes.Compare(a.k, b.k) })
	out := []byte{'{'}
	for i, t := range p {
		if i > 0 {
			out = append(out, ',')
		}
		out = quote(append(quote(out, t.k), ':'), t.v)
	}
	return append(out, '}')
}

func quote(out, s []byte) []byte {
	out = append(out, '"')
	if !utf8.Valid(s) {
		s = bytes.ToValidUTF8(s, []byte("\uFFFD"))
	}
	for _, c := range s {
		switch {
		case c == '"' || c == '\\':
			out = append(out, '\\', c)
		case c >= 32:
			out = append(out, c)
		default:
			if i := bytes.IndexByte([]byte("\b\t\n\f\r"), c); i >= 0 {
				out = append(out, '\\', "btnfr"[i])
			} else {
				out = fmt.Appendf(out, "\\u%04X", c)
			}
		}
	}
	return append(out, '"')
}
