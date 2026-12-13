//go:build !amd64 || purego

package rowlanes

import "encoding/binary"

const (
	ones uint64 = 0x0101010101010101
	high        = 128 * ones
	low         = 127 * ones
)

// A guard bit prevents borrowing between bytes. After subtraction it
// encodes a >= b. Expand that flag to seven bits to select the minimum,
// reversing the flag for maximum. Both operands must fit in seven bits.
func select7(a, b, invert uint64) uint64 {
	flag := (((a | high) - b) & high) ^ invert
	return a ^ ((a ^ b) & (flag - (flag >> 7)))
}

// Eight independent grids per word. Only state and costs need seven bits.
// Symbols retain all eight bits, including the high bit of their difference.
func scanWords(x, y []Vector, rule *Rule, work []Vector) {
	upStep, leftStep := uint64(rule.Up)*ones, uint64(rule.Left)*ones
	top, side := uint64(rule.Top)*ones, uint64(rule.Side)*ones
	equal, change := uint64(rule.Equal)*ones, uint64(rule.Equal^rule.Different)
	var invert uint64
	if rule.Max {
		invert = high
	}
	for half := 0; half < Width; half += 8 {
		for j := 0; j <= len(y); j++ {
			binary.LittleEndian.PutUint64(work[j][half:], uint64(j)*top)
		}
		for i := range x {
			a := binary.LittleEndian.Uint64(x[i][half:])
			diag := binary.LittleEndian.Uint64(work[0][half:])
			left := diag + side
			binary.LittleEndian.PutUint64(work[0][half:], left)
			for j := range y {
				d := a ^ binary.LittleEndian.Uint64(y[j][half:])
				// Bit 7 is set iff a byte differs. No carry can escape.
				different := (((d & low) + low) | d) & high
				step := equal ^ ((different >> 7) * change)
				up := binary.LittleEndian.Uint64(work[j+1][half:])
				best := select7(up+upStep, diag+step, invert)
				left = select7(left+leftStep, best, invert)
				binary.LittleEndian.PutUint64(work[j+1][half:], left)
				diag = up
			}
		}
	}
}

func scan(x, y []Vector, rule *Rule, work []Vector) {
	// Every path to a candidate is bounded by the sum of the two axes.
	maxStep := max(rule.Up, rule.Left, rule.Top, rule.Side, rule.Equal, rule.Different)
	if len(x)+len(y) <= 127 && (len(x)+len(y))*int(maxStep) <= 127 {
		scanWords(x, y, rule, work)
		return
	}
	for lane := 0; lane < Width; lane++ {
		for j := 0; j <= len(y); j++ {
			work[j][lane] = byte(j) * rule.Top
		}
		for _, a := range x {
			diag := work[0][lane]
			left := diag + rule.Side
			work[0][lane] = left
			for j, b := range y {
				up := work[j+1][lane]
				step := rule.Different
				if a[lane] == b[lane] {
					step = rule.Equal
				}
				if rule.Max {
					left = max(up+rule.Up, left+rule.Left, diag+step)
				} else {
					left = min(up+rule.Up, left+rule.Left, diag+step)
				}
				diag, work[j+1][lane] = up, left
			}
		}
	}
}
