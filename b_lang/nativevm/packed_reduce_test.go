package main

import (
	"math"
	"math/rand"
	"testing"
)

func TestWordStatsAllTails(t *testing.T) {
	r := rand.New(rand.NewSource(907))
	values := make([]int64, 10111)
	for i := range values {
		values[i] = int64(r.Intn(35)) - 14
	}
	for _, base := range []int{96, 128, 160, 320, 10000} {
		for tail := 0; tail < 32; tail++ {
			data := values[tail : base+2*tail]
			for _, limit := range []int64{math.MinInt64, -7, 0, 9, math.MaxInt64} {
				for _, equal := range []bool{false, true} {
					if got, want := reduceInts(data, limit, equal), scalarStats(data, limit, equal); got != want {
						t.Fatal(base, tail, limit, equal, got, want)
					}
				}
			}
		}
	}
}
