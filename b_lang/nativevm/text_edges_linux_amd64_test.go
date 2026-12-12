//go:build bee_native_cabi && cgo

package main

import (
	"math/rand"
	"slices"
	"strings"
	"syscall"
	"testing"
	"unsafe"
)

func compareEdgeRules(t *testing.T, text string, sep byte, prefix, suffix string) {
	t.Helper()
	rules := []textSegmentCount{
		{kind: countAllText},
		{kind: countTextPrefix, text: prefix},
		{kind: countTextSuffix, text: suffix},
	}
	got := countEdgeRules(text, sep, rules)
	want := scalarTextCounts(text, string([]byte{sep}), rules)
	if !slices.Equal(got, want) {
		t.Fatalf("length %d separator %x prefix %q suffix %q: got %v, want %v", len(text), sep, prefix, suffix, got, want)
	}
}

func TestTextEdgesBlockBoundaries(t *testing.T) {
	if countTextEdges == nil {
		t.Skip("no native byte vectors on this CPU")
	}
	rng := rand.New(rand.NewSource(432))
	for _, sep := range []byte{0, '/', 0xff} {
		for n := 0; n < 320; n++ {
			// Include missing delimiters, adjacent delimiters and literals
			// containing delimiters. Exercise every block and probe length.
			data := make([]byte, n)
			for i := range data {
				data[i] = []byte{'a', 'b', 'a', 'c', sep}[rng.Intn(5)]
			}
			for size := 0; size <= 17; size++ {
				prefix, suffix := strings.Repeat("a", size), strings.Repeat("b", 17-size)
				if n >= 18 {
					copy(data[:size], prefix)
					copy(data[n-len(suffix):], suffix)
				}
				compareEdgeRules(t, string(data), sep, prefix, suffix)
				if n >= 64 {
					k := rng.Intn(n - 32)
					compareEdgeRules(t, string(data), sep, string(data[k:k+size]), string(data[k+size:k+17]))
				}
			}
		}
	}
}

// A masked comparison must never require bytes outside a Go string.
// Protect both adjacent pages for text and literal loads at either end.
func TestTextEdgesGuardPages(t *testing.T) {
	if countTextEdges == nil {
		t.Skip("no native byte vectors on this CPU")
	}
	page := syscall.Getpagesize()
	b, err := syscall.Mmap(-1, 0, 3*page, syscall.PROT_NONE, syscall.MAP_PRIVATE|syscall.MAP_ANON)
	if err != nil {
		t.Fatal(err)
	}
	defer syscall.Munmap(b)
	data := b[page : 2*page]
	if err := syscall.Mprotect(data, syscall.PROT_READ|syscall.PROT_WRITE); err != nil {
		t.Fatal(err)
	}
	for i := range data {
		data[i] = 'a'
		if i%64 == 16 || i%64 == 15 {
			data[i] = '|'
		}
	}
	text := unsafe.String(&data[0], len(data))
	for size := 1; size <= 16; size++ {
		first, last := text[:size], text[len(text)-size:]
		for offset := 0; offset < 64; offset++ {
			compareEdgeRules(t, text[offset:], '|', first, last)
			compareEdgeRules(t, text[:page-offset], '|', last, first)
		}
	}
}
