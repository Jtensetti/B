package main

import (
	"archive/zip"
	"bytes"
	"compress/flate"
	"crypto/sha256"
	"encoding/hex"
	"fmt"
	"io"
	"os"
	"runtime"
	"sync/atomic"
)

const restartBlock = 1 << 20

// Indexed ZIP entries are ordinary DEFLATE streams with byte-aligned
// Z_FULL_FLUSH boundaries every MiB. Verify the entire materialized file's
// original content address before any caller can map or execute it.
func (b *bundle) writeIndexed(dest *os.File, s bundleFile) error {
	member := b.members["blobs/"+s.SHA256]
	offsets := b.manifest.DeflateRestarts[s.SHA256]
	count := len(offsets) + 1
	if member.Method != zip.Deflate || s.Size <= 0 || int64(count) != (s.Size-1)/restartBlock+1 {
		return fmt.Errorf("invalid DEFLATE index for %s", s.Path)
	}
	end := int64(member.CompressedSize64)
	prev := int64(0)
	for _, off := range offsets {
		if off <= prev || off >= end {
			return fmt.Errorf("invalid DEFLATE offset for %s", s.Path)
		}
		prev = off
	}
	base, err := member.DataOffset()
	if err != nil {
		return err
	}
	workers := min(runtime.GOMAXPROCS(0), count, 8)
	var next atomic.Int64
	results := make(chan error, workers)
	for k := 0; k < workers; k++ {
		go func() {
			b.inflaters <- struct{}{}
			defer func() { <-b.inflaters }()
			var err error
			r := flate.NewReader(bytes.NewReader(nil))
			defer r.Close()
			buf := make([]byte, 32<<10)
			for i := int(next.Add(1) - 1); i < count && err == nil; i = int(next.Add(1) - 1) {
				start, stop := int64(0), end
				if i > 0 {
					start = offsets[i-1]
				}
				if i < count-1 {
					stop = offsets[i]
				}
				var input io.Reader = io.NewSectionReader(b.zip, base+start, stop-start)
				if i < count-1 {
					// The flush boundary ends between blocks. Supply a final
					// empty stored block to terminate this independent reader.
					input = io.MultiReader(input, bytes.NewReader([]byte{1, 0, 0, 255, 255}))
				}
				offset := int64(i) * restartBlock
				want := min(int64(restartBlock), s.Size-offset)
				if err = r.(flate.Resetter).Reset(input, nil); err != nil {
					break
				}
				var n int64
				n, err = io.CopyBuffer(io.NewOffsetWriter(dest, offset), io.LimitReader(r, want), buf)
				if err == nil {
					var probe [1]byte
					if n, endErr := io.ReadFull(r, probe[:]); n != 0 || endErr != io.EOF {
						err = fmt.Errorf("DEFLATE segment exceeds length or is incomplete: %s", s.Path)
					}
				}
				if err == nil && n != want {
					err = fmt.Errorf("DEFLATE segment length mismatch: %s", s.Path)
				}
			}
			results <- err
		}()
	}
	var problem error
	for k := 0; k < workers; k++ {
		if e := <-results; e != nil && problem == nil {
			problem = e
		}
	}
	if problem != nil {
		return problem
	}
	h := sha256.New()
	n, err := io.Copy(h, io.NewSectionReader(dest, 0, s.Size))
	if err != nil {
		return err
	}
	if n != s.Size || hex.EncodeToString(h.Sum(nil)) != s.SHA256 {
		return fmt.Errorf("checksum mismatch: %s", s.Path)
	}
	return nil
}
