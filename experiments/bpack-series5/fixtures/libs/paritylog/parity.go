// Package paritylog tallies enabled channels in an interleaved telemetry word.
package paritylog

import "math/bits"

func SetBits(n int) int {
	total := 0
	for i := 0; i < n; i++ {
		total += bits.OnesCount16(uint16(i*2053 + 31))
	}
	return total
}
