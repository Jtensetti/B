// Package calendarwin finds periods in which two dispatch desks are both staffed.
package calendarwin

// Overlap counts shared scheduled ticks in the half-open interval [0,n).
func Overlap(n int) int {
	count := 0
	for tick := 0; tick < n; tick++ {
		if tick%31 < 7 && tick%53 < 12 {
			count++
		}
	}
	return count
}
