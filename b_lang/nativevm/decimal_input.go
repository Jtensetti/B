package main

import (
	_ "embed"
	"encoding/json"
	"sort"
	"strings"
	"sync"
	"unicode/utf8"
)

// Decimal zeroes outside ASCII from Unicode 15.0.0. Each begins ten
// consecutive decimal digits; other Unicode number-like characters are not digits.
//
//go:embed decimal_zeroes.json
var decimalZeroesData []byte

var decimalZeroes = sync.OnceValue(func() []rune {
	var values []rune
	if err := json.Unmarshal(decimalZeroesData, &values); err != nil {
		panic(err)
	}
	return values
})

func decimalSpace(r rune) bool {
	return r >= 9 && r <= 13 || r == 32 || r == 0x85 || r == 0xa0 || r == 0x1680 ||
		r >= 0x2000 && r <= 0x200a || r == 0x2028 || r == 0x2029 || r == 0x202f ||
		r == 0x205f || r == 0x3000
}

// Keep ASCII input on the simple byte path. Non-ASCII edges use the
// frozen whitespace set rather than the Go toolchain's Unicode tables.
func trimNumericInput(text string) string {
	text = strings.Trim(text, "\t\n\v\f\r ")
	if len(text) > 0 && (text[0] >= utf8.RuneSelf || text[len(text)-1] >= utf8.RuneSelf) {
		return strings.TrimFunc(text, decimalSpace)
	}
	return text
}

// New Preview Comb uses the Bee decimal spelling. Old Comb takes the Go
// spelling unchanged, so previously delivered programs keep their behavior.
func decimalInput(text string) string {
	text = trimNumericInput(text)
	if len(text) == utf8.RuneCountInString(text) {
		return text
	}
	var normalized strings.Builder
	normalized.Grow(len(text))
	zeroes := decimalZeroes()
	for _, r := range text {
		if r >= utf8.RuneSelf {
			i := sort.Search(len(zeroes), func(i int) bool { return zeroes[i]+9 >= r })
			if i < len(zeroes) && zeroes[i] <= r {
				r = '0' + (r - zeroes[i])
			}
		}
		normalized.WriteRune(r)
	}
	return normalized.String()
}
