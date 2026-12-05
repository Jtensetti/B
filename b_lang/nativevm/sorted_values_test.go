package main

import (
	"math"
	"math/big"
	"math/rand"
	"sort"
	"testing"
)

func TestSortHomogeneousValuesKeepsExactOrderAndOriginalList(t *testing.T) {
	rng := rand.New(rand.NewSource(42))
	ints := []any{new(big.Int).Lsh(big.NewInt(1), 100), big.NewInt(-9007199254740993), big.NewInt(9007199254740993)}
	for i := 0; i < 2048; i++ {
		ints = append(ints, big.NewInt(int64(rng.Intn(10000))-5000))
	}
	tests := [][]any{
		ints,
		{"å", "", "a", "日本", "Å", "ä", "e\u0301", "é", "Å"},
		{float64(9007199254740992), big.NewInt(9007199254740993), float64(-3), big.NewInt(-3)},
		{math.Copysign(0, -1), float64(0), float64(-1)},
		{[]any{big.NewInt(2)}, []any{big.NewInt(1), big.NewInt(5)}},
		nil,
	}
	for i, values := range tests {
		input := append([]any{}, values...)
		want := append([]any{}, values...)
		sort.SliceStable(want, func(a, b int) bool { return compare("<", want[a], want[b]) })
		got := sortedValues(input)
		if got == nil || !equal(got, want) || !equal(input, values) {
			t.Fatalf("case %d: changed ordering or mutated input", i)
		}
		if i == 3 && (!math.Signbit(got[1].(float64)) || math.Signbit(got[2].(float64))) {
			t.Fatal("signed zero order changed")
		}
	}
}
