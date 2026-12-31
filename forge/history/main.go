// history cuts one region out of the OpenStreetMap full history file, in one pass over the network.
// The file is never saved. docs/benchmarks.md has the steps.
package main

import (
	"bufio"
	"flag"
	"fmt"
	"os"
	"strconv"
	"strings"
	"time"
)

const planet = "https://osm-pds.s3.amazonaws.com/2026/history-261221.osm.pbf"

func main() {
	src := flag.String("src", planet, "history file: an address or a local file")
	dir := flag.String("dir", "", "folder for the outputs")
	area := flag.String("box", "", "west,south,east,north in degrees")
	margin := flag.Float64("margin", 0.5, "also keep nodes this many degrees outside the box")
	every := flag.Duration("save", time.Minute, "time between restart points")
	limit := flag.Float64("limit", 2, "edges: the most GB to read")
	ahead := flag.Int("ahead", 4, "requests at the same time")
	n := flag.Int("n", 64, "look: number of places in the file")
	ways := flag.String("ways", "", "pick: file with one way id per line")
	budget := flag.Float64("budget", 0.6, "pick: the most GB of node blocks")
	if len(os.Args) < 2 {
		fail(fmt.Errorf("use: history filter|edges|shapes|look|pick|whole -dir ... -box ..."))
	}
	flag.CommandLine.Parse(os.Args[2:])
	if os.Args[1] == "shapes" {
		w := bufio.NewWriterSize(os.Stdout, 1<<20)
		fail(shapes(*dir, w))
		fail(w.Flush())
		return
	}
	s, err := open(*src)
	fail(err)
	switch os.Args[1] {
	case "filter":
		b := parseBox(*area)
		f := &filter{dir: *dir}
		fail(f.resume(s.tag(), region{b, b.grow(*margin)}))
		if f.st.Next > 0 {
			fmt.Printf("continue at %.2f GB\n", float64(f.st.Next)/1e9)
		}
		fail(f.run(s, *every, 16<<20, *ahead))
	case "edges":
		fail(edges(*dir, s, *limit))
	case "look":
		fail(look(s, *n, parseBox(*area), *margin))
	case "whole":
		fail(whole(*dir, s))
	case "pick":
		fail(pick(s, *ways, *dir, *budget))
	default:
		fail(fmt.Errorf("unknown command %s", os.Args[1]))
	}
}

func parseBox(s string) box {
	p := strings.Split(s, ",")
	if len(p) != 4 {
		fail(fmt.Errorf("-box needs west,south,east,north"))
	}
	var b box
	for i, x := range p {
		v, err := strconv.ParseFloat(x, 64)
		fail(err)
		b[i] = int32(v*1e7 + 0.5*sign(v))
	}
	if b[0] >= b[2] || b[1] >= b[3] {
		fail(fmt.Errorf("-box is empty"))
	}
	return b
}

func sign(v float64) float64 {
	if v < 0 {
		return -1
	}
	return 1
}

func fail(err error) {
	if err != nil {
		fmt.Fprintln(os.Stderr, "error:", err)
		os.Exit(1)
	}
}
