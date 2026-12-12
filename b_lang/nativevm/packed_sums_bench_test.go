package main

import (
	"fmt"
	"math"
	"math/rand"
	"testing"
)

// Separate diagnostic for signed columns. Cover cache-resident inputs,
// larger columns and values that require widening before accumulation.
func BenchmarkPackedSelection(b *testing.B) {
	for _, n := range []int{1027, 32773, 262147} {
		for _, maxValue := range []int{127, 1 << 20, math.MaxInt32} {
			b.Run(fmt.Sprintf("%dx%d", n, maxValue), func(b *testing.B) {
				r := rand.New(rand.NewSource(662))
				data := make([]int32, n)
				for i := range data {
					data[i] = int32(r.Intn(maxValue) - r.Intn(maxValue))
				}
				threshold := int64(-maxValue / 4)
				want := scalarSmall(data, threshold, false, uint64(maxValue))
				b.SetBytes(int64(n) * 4)
				b.ResetTimer()
				for i := 0; i < b.N; i++ {
					if got := reduceSmall(data, threshold, false, uint64(maxValue)); got != want {
						b.Fatalf("%v vs %v", got, want)
					}
				}
			})
		}
	}
}
