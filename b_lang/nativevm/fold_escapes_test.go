package main

import (
	"bytes"
	"testing"
)

func TestFoldEscapesPartitions(t *testing.T) {
	// Compare every three-block split, including empty writes. Checking
	// prefixes must not commit an unfinished surrogate pair to failure.
	for _, text := range []string{
		"", "plain", "å🐝", "\xff\\uDC00", `\`, `\\`, `\u`, `\uD8`, `\uDFF`,
		`\uFFFD`, `\u005CuD800`, `\\uD800`, `\\\uD800`, `\\\\uDC00`,
		`\uD800\uDC00`, `\udbff\udFfF`, `\ud800\uDfff\uDbFf\udc00`,
		`\uD800`, `\uDfff`, `\uD800\`, `\uD800\uDC0`, `\uD800\uDC0G`,
		`\uD800\\uDC00`, `\ud800.\udc00`, `\uD800\uDBFF`, `\uD800\uE000`,
		`\u1\ud800`, `\uAB\udfff`, `\uABF\ud800`, `\u00\\uD800`,
		`\u+123\uDC00`, `\u\ud800\udc00`, `\UDEAD`, `\x\udc00`,
		`{"x":"\ud800","x":0}`, `["\\uD800","\uD83D\uDC1D","\udfff"]`,
	} {
		p := []byte(text)
		want := jsonScalarEscapes(text)
		for i := 0; i <= len(p); i++ {
			var prefix foldEscapes
			prefix.write(p[:i])
			if prefix.valid() != jsonScalarEscapes(text[:i]) {
				t.Fatalf("prefix %q: valid = %t", text[:i], prefix.valid())
			}
			for j := i; j <= len(p); j++ {
				s := prefix
				s.write(p[i:j])
				s.write(nil)
				s.write(p[j:])
				if s.valid() != want {
					t.Fatalf("%q split at %d,%d: valid = %t, want %t", text, i, j, s.valid(), want)
				}
			}
		}
	}
}

func TestFoldEscapesEveryCodeUnit(t *testing.T) {
	// Feed one byte at a time, both alone and following a high surrogate.
	const hex = "0123456789aBcDeF"
	p := []byte(`\ud800\u0000`)
	for code := 0; code <= 0xffff; code++ {
		for i := 0; i < 4; i++ {
			p[11-i] = hex[(code>>(4*i))&15]
		}
		for _, start := range []int{0, 6} {
			var s foldEscapes
			for i := start; i < len(p); i++ {
				s.write(p[i : i+1])
			}
			if s.valid() != jsonScalarEscapes(string(p[start:])) {
				t.Fatalf("%q: valid = %t", p[start:], s.valid())
			}
		}
	}
}

func TestFoldEscapesASCIIAllocations(t *testing.T) {
	block := bytes.Repeat([]byte(`{"label":"plain","value":42},`), 2048)
	allocs := testing.AllocsPerRun(100, func() {
		var s foldEscapes
		s.write(block)
		if !s.valid() {
			t.Fatal("plain block rejected")
		}
	})
	if allocs != 0 {
		t.Fatalf("allocated %v times per plain block", allocs)
	}
}
