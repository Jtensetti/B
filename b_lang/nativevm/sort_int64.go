package main

import "math/big"

// A bounded, stable radix sort for long lists of small Bee Int values. The
// caller has checked that every input is a non-nil *big.Int. Keep original
// boxes and sort their positions, using at most 16 MiB of pointer-free scratch.
// A wider integer always falls back to the exact arbitrary-precision sort.
func orderInt64(values, out []any) bool {
	if len(values) < 2048 || len(values) > 1<<20 {
		return false
	}
	keys := make([]uint64, len(values))
	sorted := true
	for i, v := range values {
		n := v.(*big.Int)
		if !n.IsInt64() {
			return false
		}
		// Move negative numbers below positive numbers in unsigned order.
		keys[i] = uint64(n.Int64()) ^ (1 << 63)
		if i > 0 && keys[i] < keys[i-1] {
			sorted = false
		}
	}
	if sorted {
		return true
	}
	order := make([]uint32, len(values))
	for i := range order {
		order[i] = uint32(i)
	}
	next := make([]uint32, len(values))
	for shift := 0; shift < 64; shift += 8 {
		var offsets [256]uint32
		for _, k := range keys {
			offsets[byte(k>>shift)]++
		}
		if offsets[byte(keys[0]>>shift)] == uint32(len(values)) {
			continue
		}
		var count uint32
		for j, freq := range offsets {
			offsets[j] = count
			count += freq
		}
		for _, pos := range order {
			key := byte(keys[pos] >> shift)
			next[offsets[key]] = pos
			offsets[key]++
		}
		order, next = next, order
	}
	for i, pos := range order {
		out[i] = values[pos]
	}
	return true
}
