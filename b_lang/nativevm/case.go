package main

import (
	_ "embed"
	"encoding/json"
	"sort"
	"strings"
)

// Freeze character mappings with the language rules, independent of the Go installation.
//
//go:embed unicode.json
var unicodeData []byte
var casing struct {
	Upper, Lower                           map[string]string
	Cased, Ignorable, Space                [][2]int
	NameStart, NameContinue, NonNormalized [][2]int
}

func init() {
	if err := json.Unmarshal(unicodeData, &casing); err != nil {
		panic(err)
	}
}
func inRanges(r rune, ranges [][2]int) bool {
	i := sort.Search(len(ranges), func(i int) bool { return ranges[i][1] >= int(r) })
	return i < len(ranges) && ranges[i][0] <= int(r)
}
func bWhitespace(r rune) bool { return inRanges(r, casing.Space) }
func bCase(s string, upper bool) string {
	table := casing.Lower
	if upper {
		table = casing.Upper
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
				if !inRanges(next, casing.Ignorable) {
					final = !inRanges(next, casing.Cased)
					break
				}
			}
			if final {
				c = "ς"
			}
		}
		b.WriteString(c)
		if !inRanges(r, casing.Ignorable) {
			previousCased = inRanges(r, casing.Cased)
		}
	}
	return b.String()
}
