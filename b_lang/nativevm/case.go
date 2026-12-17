package main

import (
	_ "embed"
	"encoding/json"
	"sort"
	"strings"
	"sync"
	"unicode/utf8"
)

// Freeze character mappings with the language rules, independent of the Go installation.
//
//go:embed unicode.json
var unicodeData []byte

type casingTables struct {
	Upper, Lower                           map[string]string
	Cased, Ignorable, Space                [][2]int
	NameStart, NameContinue, NonNormalized [][2]int
}

// Decoded on first use so that starting a sealed package does not pay for it.
var casing = sync.OnceValue(func() *casingTables {
	var t casingTables
	if err := json.Unmarshal(unicodeData, &t); err != nil {
		panic(err)
	}
	return &t
})

func inRanges(r rune, ranges [][2]int) bool {
	i := sort.Search(len(ranges), func(i int) bool { return ranges[i][1] >= int(r) })
	return i < len(ranges) && ranges[i][0] <= int(r)
}

// strip also accepts the four ASCII separators excluded from numeric input.
func bWhitespace(r rune) bool { return r >= 0x1c && r <= 0x1f || decimalSpace(r) }

func bCase(s string, upper bool) string {
	// ASCII maps exactly as in the frozen tables. Mixed text needs the
	// whole input, including a preceding ASCII letter for final sigma.
	for i := 0; i < len(s); i++ {
		if s[i] >= utf8.RuneSelf {
			return unicodeCase(s, upper)
		}
	}
	if upper {
		return strings.ToUpper(s)
	}
	return strings.ToLower(s)
}

func unicodeCase(s string, upper bool) string {
	table := casing().Lower
	if upper {
		table = casing().Upper
	}
	runes := []rune(s)
	var b strings.Builder
	previousCased := false
	for i, r := range runes {
		c := string(r)
		if replacement, ok := table[c]; ok {
			c = replacement
		}
		if !upper && r == 'Σ' && previousCased {
			final := true
			for _, next := range runes[i+1:] {
				if !inRanges(next, casing().Ignorable) {
					final = !inRanges(next, casing().Cased)
					break
				}
			}
			if final {
				c = "ς"
			}
		}
		b.WriteString(c)
		if !inRanges(r, casing().Ignorable) {
			previousCased = inRanges(r, casing().Cased)
		}
	}
	return b.String()
}
