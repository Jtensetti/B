package main

import (
	"strings"
	"testing"
)

func TestASCIICaseMatchesFrozenTables(t *testing.T) {
	for _, upper := range []bool{false, true} {
		table := casing().Lower
		if upper {
			table = casing().Upper
		}
		var input, want strings.Builder
		for r := rune(0); r < 128; r++ {
			input.WriteRune(r)
			if replacement, ok := table[string(r)]; ok {
				want.WriteString(replacement)
			} else {
				want.WriteRune(r)
			}
		}
		got := bCase(input.String(), upper)
		if got != want.String() {
			t.Fatalf("ASCII casing diverged from the frozen table (upper=%t)", upper)
		}
		if n := testing.AllocsPerRun(10, func() { bCase(got, upper) }); n != 0 {
			t.Fatalf("unchanged ASCII allocated %.0f times", n)
		}
	}
}

func TestMixedCaseKeepsASCIIPrefixContext(t *testing.T) {
	if bCase("AΣ AΣB", false) != "aς aσb" || bCase("prefixß", true) != "PREFIXSS" {
		t.Fatal("mixed text lost contextual casing or expansion")
	}
}
