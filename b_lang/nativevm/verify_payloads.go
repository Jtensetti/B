package main

import (
	"cmp"
	"io"
	"slices"
	"sync"
	"sync/atomic"
)

// A Verify still uses the portable ZIP reader and the original SHA-256/CRC
// checks for every blob. Only distinct blobs can be verified concurrently.
func (b *bundle) verifyPayloads(files []bundleFile) error {
	compressedSize := func(file bundleFile) uint64 {
		return b.members["blobs/"+file.SHA256].CompressedSize64
	}
	large := 0
	for _, file := range files {
		if compressedSize(file) >= 1<<20 {
			large++
		}
	}
	workers := min(large, cap(b.inflaters), 4)
	if workers < 2 {
		for _, file := range files {
			if err := b.writeBlob(io.Discard, file); err != nil {
				return err
			}
		}
		return nil
	}
	// Schedule larger payloads first so they overlap with the smaller ones.
	slices.SortStableFunc(files, func(a, z bundleFile) int {
		return cmp.Compare(compressedSize(z), compressedSize(a))
	})
	var next atomic.Int64
	var stopped atomic.Bool
	var once sync.Once
	var firstErr error
	var group sync.WaitGroup
	group.Add(workers)
	for range workers {
		go func() {
			defer group.Done()
			for !stopped.Load() {
				i := next.Add(1) - 1
				if i >= int64(len(files)) {
					return
				}
				if err := b.writeBlob(io.Discard, files[i]); err != nil {
					once.Do(func() { firstErr = err })
					stopped.Store(true)
					return
				}
			}
		}()
	}
	group.Wait()
	return firstErr
}
