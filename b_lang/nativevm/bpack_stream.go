package main

import (
	"crypto/sha256"
	"io"
	"math"
)

// Overlap hashing with reading and writing large stored members. The zip
// reader still checks size, descriptor and CRC. Only unpublished files are
// written. Join the worker before returning the caller's buffer, even on error.
func streamStored(dst io.Writer, src io.Reader, scratch []byte) (int64, []byte, error) {
	chunks := make(chan []byte)
	done := make(chan []byte, 1)
	go func() {
		h := sha256.New()
		for block := range chunks {
			h.Write(block)
		}
		done <- h.Sum(nil)
	}()
	// Each synchronous send proves the previous block is free for reuse.
	a, b := scratch, make([]byte, len(scratch))
	var size int64
	var err error
	for {
		var n int
		n, err = src.Read(a)
		if n > 0 {
			chunks <- a[:n]
			written, werr := dst.Write(a[:n])
			size += int64(written)
			if werr != nil {
				err = werr
				break
			}
			if written != n {
				err = io.ErrShortWrite
				break
			}
			a, b = b, a
		}
		if err != nil {
			if err == io.EOF {
				err = nil
			}
			break
		}
	}
	close(chunks)
	return size, <-done, err
}

// independentShare estimates the per-worker load after grouping aliases.
// Only a member larger than its share should occupy another CPU with a
// separate hashing worker. Otherwise independent files already fill the
// machine and switching between two goroutines per member adds overhead.
func independentShare(work [][]bundleFile, cpus int) int64 {
	var size int64
	for _, group := range work {
		if group[0].Size > math.MaxInt64-size {
			return math.MaxInt64 // stick to inline verification on overflow
		}
		size += group[0].Size
	}
	return size / int64(cpus)
}
