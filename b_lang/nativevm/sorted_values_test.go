package main

import (
	"math"
	"math/big"
	"math/rand"
	"slices"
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

func TestSortHomogeneousFloatsMatchesStableRepresentation(t *testing.T) {
	rng := rand.New(rand.NewSource(11))
	ns := []any{math.Copysign(0, -1), float64(0), math.Inf(-1), math.Inf(1),
		-math.SmallestNonzeroFloat64, math.SmallestNonzeroFloat64}
	for i := 0; i < 2048; i++ {
		switch i % 4 {
		case 0:
			ns = append(ns, math.Copysign(0, -1))
		case 1:
			ns = append(ns, float64(rng.Intn(2048)-1024)/8)
		case 2:
			ns = append(ns, float64(0))
		case 3:
			ns = append(ns, float64(rng.Intn(201)-100))
		}
	}
	for _, values := range [][]any{ns, append([]any{math.Float64frombits(0x7ff8000000000031)}, ns...)} {
		want := append([]any{}, values...)
		sort.SliceStable(want, func(a, b int) bool { return compare("<", want[a], want[b]) })
		got := sortedValues(values)
		for i := range got {
			if math.Float64bits(got[i].(float64)) != math.Float64bits(want[i].(float64)) {
				t.Fatalf("changed stable Float bits at index %d: %v vs %v", i, got[i], want[i])
			}
		}
	}
}

func TestOrderInt64PreservesExactBoxesAndInput(t *testing.T) {
	rng := rand.New(rand.NewSource(42))
	for _, size := range []int{2048, 8193} {
		values := make([]any, size)
		for i := range values {
			values[i] = big.NewInt(int64(rng.Uint64()))
		}
		for i, n := range []int64{math.MinInt64, math.MaxInt64, -9007199254740993, -1, 0, 0, 9007199254740993, math.MinInt64} {
			values[i] = big.NewInt(n)
		}
		for pass := 0; pass < 3; pass++ {
			before := slices.Clone(values)
			want := slices.Clone(values)
			sort.SliceStable(want, func(i, j int) bool { return want[i].(*big.Int).Cmp(want[j].(*big.Int)) < 0 })
			got := sortedValues(values)
			if !slices.Equal(got, want) || !slices.Equal(values, before) {
				t.Fatalf("size %d pass %d lost exact order, representation or input", size, pass)
			}
			if pass == 0 {
				values = got
			} else {
				for i := range values {
					values[i] = big.NewInt(int64(rng.Intn(32)))
				}
			}
		}
		values[len(values)-1] = new(big.Int).Lsh(big.NewInt(1), 100)
		if orderInt64(values, slices.Clone(values)) {
			t.Fatal("ordered a value wider than int64 without falling back")
		}
	}
}

func BenchmarkOrderIntegers(b *testing.B) {
	values := make([]any, 32768)
	rng := rand.New(rand.NewSource(12))
	for i := range values {
		values[i] = big.NewInt(int64(rng.Uint64()))
	}
	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		sortedValues(values)
	}
}
