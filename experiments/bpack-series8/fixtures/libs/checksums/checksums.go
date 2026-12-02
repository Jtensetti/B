package checksums

import "hash/crc32"

// Buckets sums the checksum-derived routing buckets of incoming records.
func Buckets(n int) int {
	records := []string{"east/12", "south/7", "west/008", "north/924", "island"}
	total := 0
	for i := 0; i < n; i++ {
		data := []byte(records[(2*i+1)%len(records)])
		total += int(crc32.ChecksumIEEE(data) % 1009)
	}
	return total
}
