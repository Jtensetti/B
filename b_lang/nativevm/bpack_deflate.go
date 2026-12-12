package main

import (
	"archive/zip"
	"bufio"
	"bytes"
	"compress/flate"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"fmt"
	"hash/crc32"
	"io"
	"os"
	"runtime"
	"sync"
	"sync/atomic"
)

const restartBlock = 1 << 20

// Each worker owns its decoder and receives one independently bounded block.
type indexedInflater interface {
	inflate(input io.Reader, compressed int64, output io.Writer, expected int64) error
	close()
}

type goIndexedInflater struct {
	reader io.ReadCloser
	source *bufio.Reader
	buffer []byte
}

func newGoIndexedInflater(buf []byte) *goIndexedInflater {
	return &goIndexedInflater{reader: flate.NewReader(bytes.NewReader(nil)), buffer: buf}
}

func (d *goIndexedInflater) close() { d.reader.Close() }

func (d *goIndexedInflater) inflate(input io.Reader, compressed int64, output io.Writer, expected int64) error {
	if expected <= 0 || expected > restartBlock || len(d.buffer) == 0 {
		return errors.New("invalid DEFLATE block size")
	}
	// flate reads individual bytes through a 4 KiB reader by default.
	// Amortize archive reads across each bounded section, reusing one
	// buffer per active worker. Tiny inputs need no extra allocation.
	if d.source == nil && compressed > 4<<10 {
		d.source = bufio.NewReaderSize(nil, 128<<10)
	}
	if d.source != nil {
		d.source.Reset(input)
		input = d.source
	}
	if err := d.reader.(flate.Resetter).Reset(input, nil); err != nil {
		return err
	}
	// Combine the decoder's short dictionary flushes into full writes
	// without ever consuming or writing beyond the declared block.
	for left := expected; left > 0; {
		chunk := d.buffer[:min(left, int64(len(d.buffer)))]
		if _, err := io.ReadFull(d.reader, chunk); err != nil {
			return err
		}
		n, err := output.Write(chunk)
		if err != nil {
			return err
		}
		if n != len(chunk) {
			return io.ErrShortWrite
		}
		left -= int64(n)
	}
	var probe [1]byte
	if remaining, err := io.ReadFull(d.reader, probe[:]); remaining != 0 || err != io.EOF {
		return errors.New("incomplete or wrong-sized DEFLATE block")
	}
	return nil
}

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
	var wg sync.WaitGroup
	wg.Add(workers)
	completed := make(chan indexedBlock, workers)
	for k := 0; k < workers; k++ {
		go func() {
			defer wg.Done()
			buf := b.takeBuffer()
			defer func() { b.inflaters <- buf }()
			var err error
			decoder := newIndexedInflater(buf)
			defer decoder.close()
			for i := int(next.Add(1) - 1); i < count && err == nil; i = int(next.Add(1) - 1) {
				start, stop := int64(0), end
				if i > 0 {
					start = offsets[i-1]
				}
				if i < count-1 {
					stop = offsets[i]
				}
				compressed := stop - start
				var input io.Reader = io.NewSectionReader(b.zip, base+start, compressed)
				if i < count-1 {
					// The flush boundary ends between blocks. Supply a final
					// empty stored block to terminate this independent reader.
					suffix := []byte{1, 0, 0, 255, 255}
					input = io.MultiReader(input, bytes.NewReader(suffix))
					compressed += int64(len(suffix))
				}
				offset := int64(i) * restartBlock
				want := min(int64(restartBlock), s.Size-offset)
				err = decoder.inflate(input, compressed, io.NewOffsetWriter(dest, offset), want)
				completed <- indexedBlock{i, err}
			}
		}()
	}
	go func() {
		wg.Wait()
		close(completed)
	}()
	return verifyIndexed(dest, s, member.CRC32, count, completed)
}

type indexedBlock struct {
	index int
	err   error
}

// Read each completed prefix while workers inflate later blocks. Both hashes
// still cover the whole staged file in byte order. Drain workers on any error
// before writeBlob can truncate the file and fall back to the ZIP reader.
func verifyIndexed(dest io.ReaderAt, s bundleFile, checksum uint32, count int, completed <-chan indexedBlock) error {
	h, crc := sha256.New(), crc32.NewIEEE()
	out := io.MultiWriter(h, crc)
	buf := make([]byte, 64<<10)
	ready := make([]bool, count)
	frontier := 0
	var problem error
	for block := range completed {
		if problem != nil {
			continue
		}
		if block.err != nil {
			problem = block.err
			continue
		}
		ready[block.index] = true
		if block.index != frontier {
			continue
		}
		start := int64(frontier) * restartBlock
		for frontier < count && ready[frontier] {
			frontier++
		}
		size := min(s.Size, int64(frontier)*restartBlock) - start
		n, err := io.CopyBuffer(out, io.NewSectionReader(dest, start, size), buf)
		if err != nil {
			problem = err
		} else if n != size {
			problem = io.ErrUnexpectedEOF
		}
	}
	if problem != nil {
		return problem
	}
	if frontier != count || crc.Sum32() != checksum || hex.EncodeToString(h.Sum(nil)) != s.SHA256 {
		return fmt.Errorf("checksum mismatch: %s", s.Path)
	}
	return nil
}
