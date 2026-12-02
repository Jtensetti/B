// Package netzones assigns a priority to each IPv4 address in a traffic capture.
package netzones

import "net/netip"

func Classify(n int) int {
	region := netip.MustParsePrefix("10.7.64.0/19")
	local := netip.MustParsePrefix("10.7.92.0/24")
	total := 0
	for i := 0; i < n; i++ {
		word := uint16(i*53 + 17)
		addr := netip.AddrFrom4([4]byte{10, 7, byte(word >> 8), byte(word)})
		switch {
		case local.Contains(addr):
			total += 7
		case region.Contains(addr):
			total += 2
		}
	}
	return total
}
