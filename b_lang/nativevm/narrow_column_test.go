package main

import (
	"encoding/json"
	"math"
	"math/big"
	"slices"
	"testing"
)

func TestNarrowAndWiden(t *testing.T) {
	for _, last := range []int64{0, math.MaxInt32, math.MinInt32, math.MinInt32 - 1, math.MaxInt32 + 1, math.MaxInt64} {
		a := make([]int64, 1037)
		a[6] = -222
		a[19] = 1234
		a[len(a)-1] = last
		raw, _ := json.Marshal(a)
		xs := packJSONInts(string(raw))
		if xs == nil || xs.size() != len(a) || (xs.small != nil) != (last == int64(int32(last))) {
			t.Fatal(last)
		}
		for i, v := range a {
			if xs.at(i) != v || xs.materialize()[i].(*big.Int).Int64() != v {
				t.Fatal(i)
			}
		}
		if xs.fitsSum() && xs.total() != last+1012 {
			t.Fatal("total", last)
		}
		sorted := xs.ordered()
		if !slices.Equal(xs.widen(), a) {
			t.Fatal("mutation")
		}
		slices.Sort(a)
		if !slices.Equal(sorted.widen(), a) {
			t.Fatal("order")
		}
	}
}

func TestNarrowLaneOverflow(t *testing.T) {
	for _, m := range []int64{0, 1, 1234567, math.MaxInt32 / 8, math.MaxInt32, 1 << 31} {
		a := make([]int32, 65551)
		for i := range a {
			if i%3 == 0 || m == 1<<31 {
				a[i] = int32(-m)
			} else {
				a[i] = int32(m)
			}
		}
		for _, bound := range []int64{0, m, -m, math.MinInt64, math.MaxInt64} {
			for _, eq := range []bool{false, true} {
				for skip := 0; skip < 16; skip++ {
					got := reduceSmall(a[skip:], bound, eq, uint64(m))
					want := scalarSmall(a[skip:], bound, eq, uint64(m))
					if got != want {
						t.Fatal(m, bound, eq, skip, got, want)
					}
				}
			}
		}
	}
}
