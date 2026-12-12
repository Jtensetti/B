package main

import (
	"slices"
	"strings"
	"testing"
)

func TestTextEdgesMatchScalar(t *testing.T) {
	for _, sep := range []string{"|", "\n", "\x00", "🐝"} {
		for _, prefix := range []string{"", sep, "å", "\x00x", strings.Repeat("x", 77)} {
			for _, suffix := range []string{"", sep, "ö", "🐝", strings.Repeat("y", 91)} {
				rules := []textSegmentCount{{kind: countTextSuffix, text: suffix}, {kind: countAllText}, {kind: countTextPrefix, text: prefix}, {kind: countTextPrefix, text: ""}, {kind: countTextSuffix, text: suffix}}
				for pad := 0; pad < 32; pad++ {
					text := strings.Repeat("p", pad) + strings.Repeat(sep+sep+prefix+"å🐝ö"+suffix+sep+"b", 400) + strings.Repeat("x", 4097)
					if pad%2 == 0 {
						text += sep
					}
					want := scalarTextCounts(text, sep, rules)
					if got := countTextSegments(text, sep, rules); !slices.Equal(got, want) {
						t.Fatalf("pad %d %q %q %q: %v vs %v", pad, sep, prefix, suffix, got, want)
					}
				}
			}
		}
	}
	for _, rules := range [][]textSegmentCount{
		{{kind: countTextPrefix, text: "A"}, {kind: countTextPrefix, text: "B"}},
		{{kind: countTextSuffix, text: "A"}, {kind: countTextSuffix, text: "B"}},
		{{kind: countTextSubstring, text: "A"}},
	} {
		text := strings.Repeat("A/BA/AA/B/", 1024)
		if !slices.Equal(countTextSegments(text, "/", rules), scalarTextCounts(text, "/", rules)) {
			t.Fatal("multi-rule fallback")
		}
	}
}

func TestTextEdgesShortLiterals(t *testing.T) {
	for n := 1; n <= 18; n++ {
		a := strings.Repeat("x", n)
		rules := []textSegmentCount{{kind: countTextPrefix, text: a}, {kind: countTextSuffix, text: a}}
		for j := range a {
			row := a[:j] + "y" + a[j+1:]
			text := strings.Repeat(a+"|"+a[1:]+"|"+row+"|"+row+a+"|"+a+row+"|", 1024)
			if !slices.Equal(countTextSegments(text, "|", rules), scalarTextCounts(text, "|", rules)) {
				t.Fatal(n, j)
			}
		}
	}
}

func TestTextCountOnlyMatchesSplit(t *testing.T) {
	rules := []textSegmentCount{{kind: countAllText}}
	for _, sep := range []string{"a", "aba", "aa", "🐝", "\x00", "\r\n"} {
		for _, data := range []string{"", sep, "abababa", "aaaaa", strings.Repeat(sep+"ö"+sep, 2048)} {
			want := len(strings.Split(data, sep))
			if got := countTextSegments(data, sep, rules); len(got) != 1 || got[0] != int64(want) {
				t.Fatalf("length %d, separator %q: got %v, want %d", len(data), sep, got, want)
			}
		}
	}
}

func TestTextMultipleAffixesMatchSplit(t *testing.T) {
	text := strings.Repeat("|Göteborg|Örebro kr|blå|G|Ö|", 512)
	for _, kind := range []uint8{countTextPrefix, countTextSuffix} {
		var rules []textSegmentCount
		for i := 0; i < maxTextSegmentFields; i++ {
			needle := strings.Repeat("x", i)
			rules = append(rules, textSegmentCount{kind: kind, text: needle})
			text += needle + "|"
		}
		for _, control := range [][]textSegmentCount{
			rules,
			{
				{kind: countTextSuffix, text: "å"}, {kind: countTextPrefix, text: "G"},
				{kind: countAllText}, {kind: countTextSuffix, text: "kr"},
				{kind: countTextPrefix, text: "Gö"}, {kind: countTextPrefix, text: "Ö"},
				{kind: kind, text: ""}, {kind: kind, text: "|"}, {kind: kind, text: "Ö"},
			},
		} {
			want := scalarTextCounts(text, "|", control)
			got := countTextSegments(text, "|", control)
			if !slices.Equal(got, want) {
				t.Fatalf("multi-edge count: got %v, want %v", got, want)
			}
		}
	}
}
