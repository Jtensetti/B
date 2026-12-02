// Package telemetry checks the wire bytes of a periodic calibration signal.
package telemetry

import "hash/adler32"

// Fingerprint returns the Adler-32 of the first n calibration bytes.
func Fingerprint(n int) int {
	h := adler32.New()
	var buf [8192]byte
	at := 0
	for at < n {
		size := min(len(buf), n-at)
		for j := 0; j < size; j++ {
			buf[j] = byte(((at+j)*73 + 19) % 251)
		}
		h.Write(buf[:size])
		at += size
	}
	return int(h.Sum32())
}
