package main

import (
	"strings"
	"testing"
	"unicode/utf8"
)

func TestStripMatchesFrozenWhitespace(t *testing.T) {
	space := casing().Space
	for r := rune(0); r <= utf8.MaxRune; r++ {
		if bWhitespace(r) != inRanges(r, space) {
			t.Fatalf("strip diverged from frozen whitespace at %U", r)
		}
	}
	const input = "\x1c\x1d16 / 9\x1e\x1f"
	var m machine
	for _, name := range []string{"trim", "str_trim"} {
		if got := m.word(name, []any{input}); got != "16 / 9" {
			t.Fatalf("%s returned %q", name, got)
		}
	}
	if trimNumericInput(input) != input {
		t.Fatal("numeric input accepted ASCII separators")
	}
}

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
