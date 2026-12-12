package main

import (
	"math"
	"math/rand"
	"slices"
	"testing"
)

func TestPackedOrderDistributions(t *testing.T) {
	if orderWords == nil {
		t.Skip("no native vector ordering on this CPU")
	}
	rng := rand.New(rand.NewSource(8828))
	for _, n := range []int{9, 17, 24, 25, 32, 33, 47, 48, 49, 63, 64, 65, 159, 257, 1024, 4095, 32769, 131072} {
		for pattern := 0; pattern < 6; pattern++ {
			// Leave input deliberately unaligned to vector boundaries.
			words := make([]int64, n+1)
			data := words[1:]
			for i := range data {
				switch pattern {
				case 0:
					data[i] = int64(rng.Uint64())
				case 1:
					data[i] = int64(n - i)
				case 2:
					data[i] = int64(rng.Intn(7) - 3)
				case 3:
					data[i] = math.MinInt64
					if i%2 == 0 {
						data[i] = math.MaxInt64
					}
				case 4:
					data[i] = int64((i / 16) % 5)
				case 5:
					data[i] = int64(min(i, n-i))
				}
			}
			before := slices.Clone(data)
			got := orderWords(data)
			if !slices.Equal(data, before) {
				t.Fatal("input modified", n, pattern)
			}
			if got == nil {
				if pattern == 0 {
					t.Fatal("unexpected fallback on full-width data", n)
				}
				got = (&packedInts{data: data}).ordered().data
			}
			slices.Sort(before)
			if !slices.Equal(got, before) {
				t.Fatal("incorrect ordering", n, pattern)
			}
		}
	}
}

func TestPackedOrderEqualSubtrees(t *testing.T) {
	if orderWords == nil {
		t.Skip("no native vector ordering on this CPU")
	}
	for n := 65; n < 257; n++ {
		data := make([]int64, n)
		for i := range data {
			if i < n/2 {
				data[i] = math.MinInt64
			} else {
				data[i] = math.MaxInt64
			}
		}
		// Root median is MaxInt64, each strict child contains only
		// equal words. Both should finish inside the vector routine.
		if !slices.Equal(orderWords(data), data) {
			t.Fatal(n)
		}
	}
}
