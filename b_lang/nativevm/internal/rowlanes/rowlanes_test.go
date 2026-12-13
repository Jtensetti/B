package rowlanes

import (
	"math/rand"
	"slices"
	"testing"
)

// Use a full matrix of ordinary ints and separate lanes as an oracle for
// both the portable rolling buffer and the SIMD implementation.
func matrix(x, y []Vector, lane int, r Rule) int {
	stride := len(y) + 1
	grid := make([]int, (len(x)+1)*stride)
	for j := range y {
		grid[j+1] = (j + 1) * int(r.Top)
	}
	for i, a := range x {
		offset := (i + 1) * stride
		grid[offset] = (i + 1) * int(r.Side)
		for j, b := range y {
			p := offset + j + 1
			u, l := grid[p-stride]+int(r.Up), grid[p-1]+int(r.Left)
			d := grid[p-stride-1]
			if a[lane] != b[lane] {
				d += int(r.Different)
			} else {
				d += int(r.Equal)
			}
			if max(u, l, d) > 255 {
				panic("unbounded test rule")
			}
			grid[p] = min(u, l, d)
			if r.Max {
				grid[p] = max(u, l, d)
			}
		}
	}
	return grid[len(grid)-1]
}

func TestGrids(t *testing.T) {
	rng := rand.New(rand.NewSource(42))
	check := func(m, n int, r Rule) {
		t.Helper()
		x, y := make([]Vector, m), make([]Vector, n)
		for _, seq := range [][]Vector{x, y} {
			for i := range seq {
				for k := range seq[i] {
					seq[i][k] = byte(rng.Intn(256))
					if k%3 == 0 {
						seq[i][k] = 255
					} else if k%3 == 1 {
						seq[i][k] %= 3
					}
				}
			}
		}
		x0, y0 := slices.Clone(x), slices.Clone(y)
		work := make([]Vector, n+3)
		for i := range work {
			for k := range work[i] {
				work[i][k] = 193
			}
		}
		canary := work[0]
		for _, r.Max = range []bool{false, true} {
			got := Apply(x, y, r, work[1:n+2])
			if work[0] != canary || work[n+2] != canary || !slices.Equal(x, x0) || !slices.Equal(y, y0) {
				t.Fatal("scan wrote outside its scratch row")
			}
			for k, v := range got {
				if want := matrix(x, y, k, r); int(v) != want {
					t.Fatalf("%dx%d lane %d, rule %+v: got %d, want %d", m, n, k, r, v, want)
				}
			}
		}
	}
	check(0, 0, Rule{})
	check(0, 255, Rule{Top: 1})
	check(255, 0, Rule{Side: 1})
	check(1, 1, Rule{Up: 255, Left: 254, Equal: 253, Different: 252})
	check(63, 64, Rule{Up: 1, Left: 1, Top: 1, Side: 1})
	check(64, 64, Rule{Up: 1, Left: 1, Top: 1, Side: 1})
	check(128, 127, Rule{Up: 1, Left: 1, Top: 1, Side: 1})
	for i := 0; i < 500; i++ {
		m, n := rng.Intn(25), rng.Intn(25)
		cost := func() byte { return byte(rng.Intn(1 + 255/max(m+n, 1))) }
		check(m, n, Rule{Up: cost(), Left: cost(), Equal: cost(), Different: cost(), Top: cost(), Side: cost()})
	}
}

// Only bit 7 differs in alternating lanes. Both reductions must distinguish
// these from exact matches without carrying into the neighbouring lane.
func TestHighSymbols(t *testing.T) {
	var x, y [1]Vector
	var work [2]Vector
	for k := range x[0] {
		x[0][k] = byte(255 - k)
		y[0][k] = x[0][k] ^ byte((k%2)<<7)
	}
	for _, r := range []Rule{
		{Equal: 53, Different: 3, Up: 63, Left: 62},
		{Equal: 3, Different: 53, Max: true},
	} {
		got := Apply(x[:], y[:], r, work[:])
		for k, value := range got {
			if want := matrix(x[:], y[:], k, r); int(value) != want {
				t.Fatalf("lane %d rule %+v: got %d, want %d", k, r, value, want)
			}
		}
	}
}

func TestShortBuffer(t *testing.T) {
	defer func() {
		if recover() == nil {
			t.Fatal("accepted a scratch row with no room for the first column")
		}
	}()
	Apply(nil, make([]Vector, 1), Rule{}, make([]Vector, 1, 2))
}

func BenchmarkGrid(b *testing.B) {
	var x, y [8]Vector
	var work [9]Vector
	r := Rule{Up: 2, Left: 3, Equal: 1, Different: 5, Top: 4, Side: 1}
	b.ReportAllocs()
	for i := 0; i < b.N; i++ {
		Apply(x[:], y[:], r, work[:])
	}
}
