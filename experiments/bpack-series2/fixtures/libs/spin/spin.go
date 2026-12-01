// Package spin is a CPU-bound kernel for start and runtime measurements.
package spin

// Spin returns the sum of i mod 97 for 0 <= i < n.
func Spin(n int) int {
	s := 0
	for i := 0; i < n; i++ {
		s += i % 97
	}
	return s
}
