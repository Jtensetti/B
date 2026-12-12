package main

import (
	"archive/zip"
	"bytes"
	"compress/flate"
	"crypto/sha256"
	"fmt"
	"hash/crc32"
	"io"
	"math/rand"
	"os"
	"path/filepath"
	"testing"
)

type indexedInputCounter struct {
	io.Reader
	calls int
}

func (c *indexedInputCounter) Read(p []byte) (int, error) {
	c.calls++
	return c.Reader.Read(p)
}

type indexedOutputCounter struct {
	io.Writer
	calls int
}

func (c *indexedOutputCounter) Write(p []byte) (int, error) {
	c.calls++
	return c.Writer.Write(p)
}

func TestGoIndexedInflaterBatchesIO(t *testing.T) {
	const batch = 128 << 10
	d := newGoIndexedInflater(make([]byte, batch))
	defer d.close()
	random := rand.New(rand.NewSource(42))
	for _, size := range []int{1, restartBlock, batch + 1, batch - 1, 17} {
		want := make([]byte, size)
		for i := range want {
			want[i] = byte(random.Intn(32))
		}
		var packed, got bytes.Buffer
		enc, err := flate.NewWriter(&packed, flate.HuffmanOnly)
		if err != nil {
			t.Fatal(err)
		}
		if _, err := enc.Write(want); err != nil {
			t.Fatal(err)
		}
		if err := enc.Close(); err != nil {
			t.Fatal(err)
		}
		input := &indexedInputCounter{Reader: bytes.NewReader(packed.Bytes())}
		output := &indexedOutputCounter{Writer: &got}
		if err := d.inflate(input, int64(packed.Len()), output, int64(size)); err != nil {
			t.Fatal(err)
		}
		if !bytes.Equal(got.Bytes(), want) {
			t.Fatalf("wrong bytes after decoder reset for size %d", size)
		}
		if size == 1 && d.source != nil {
			t.Fatal("allocated a large input buffer for a tiny block")
		}
		if input.calls > (packed.Len()+batch-1)/batch || output.calls != (size+batch-1)/batch {
			t.Fatalf("size %d: %d reads, %d writes", size, input.calls, output.calls)
		}
	}
}

func TestGoIndexedInflaterRejectsIncompleteTransfers(t *testing.T) {
	d := newGoIndexedInflater(make([]byte, 128<<10))
	defer d.close()
	// One final, uncompressed DEFLATE block with a three-byte payload.
	data := []byte{1, 3, 0, 252, 255, 'a', 'b', 'c'}
	inflate := func(src []byte, dst io.Writer, size int64) error {
		return d.inflate(bytes.NewReader(src), int64(len(src)), dst, size)
	}
	if err := inflate(data, shortArchiveWriter{}, 3); err != io.ErrShortWrite {
		t.Fatalf("short write: %v", err)
	}
	for _, size := range []int64{0, 2, 4, restartBlock + 1} {
		if err := inflate(data, io.Discard, size); err == nil {
			t.Fatalf("accepted incorrect length %d", size)
		}
	}
	// Reaching the expected length does not establish a final block.
	missingEnd := append([]byte{0}, data[1:]...)
	if err := inflate(missingEnd, io.Discard, 3); err == nil {
		t.Fatal("accepted missing DEFLATE end marker")
	}
	if err := inflate(data[:len(data)-1], io.Discard, 3); err == nil {
		t.Fatal("accepted truncated data")
	}
	if err := inflate(data, io.Discard, 3); err != nil {
		t.Fatalf("could not reset after failure: %v", err)
	}
}

func TestIndexedExtractionChecksTheWholeFileAndZIPChecksum(t *testing.T) {
	// Stored DEFLATE blocks are independent after a byte-aligned flush.
	// Use a short final segment so both reader boundary conditions are covered.
	first := bytes.Repeat([]byte{27}, restartBlock)
	last := []byte("verified final bytes")
	var compressed bytes.Buffer
	encoder, err := flate.NewWriter(&compressed, flate.NoCompression)
	if err != nil {
		t.Fatal(err)
	}
	if _, err := encoder.Write(first); err != nil {
		t.Fatal(err)
	}
	if err := encoder.Flush(); err != nil {
		t.Fatal(err)
	}
	offset := int64(compressed.Len())
	if _, err := encoder.Write(last); err != nil {
		t.Fatal(err)
	}
	if err := encoder.Close(); err != nil {
		t.Fatal(err)
	}

	want := append(first, last...)
	hash := fmt.Sprintf("%x", sha256.Sum256(want))
	spec := bundleFile{Path: "table", SHA256: hash, Size: int64(len(want))}
	name := "blobs/" + hash
	temp := t.TempDir()
	path := filepath.Join(temp, "sample.zip")
	f, err := os.Create(path)
	if err != nil {
		t.Fatal(err)
	}
	writer := zip.NewWriter(f)
	header := zip.FileHeader{Name: name, Method: zip.Deflate, CRC32: crc32.ChecksumIEEE(want),
		CompressedSize64: uint64(compressed.Len()), UncompressedSize64: uint64(len(want))}
	entry, err := writer.CreateRaw(&header)
	if err != nil {
		t.Fatal(err)
	}
	if _, err := entry.Write(compressed.Bytes()); err != nil {
		t.Fatal(err)
	}
	if err := writer.Close(); err != nil {
		t.Fatal(err)
	}
	if err := f.Close(); err != nil {
		t.Fatal(err)
	}
	source, err := os.Open(path)
	if err != nil {
		t.Fatal(err)
	}
	defer source.Close()
	meta, err := source.Stat()
	if err != nil {
		t.Fatal(err)
	}
	archive, err := zip.NewReader(source, meta.Size())
	if err != nil {
		t.Fatal(err)
	}
	member := archive.File[0]
	b := bundle{zip: source, members: map[string]*zip.File{name: member}, inflaters: make(chan []byte, 2),
		manifest: bundleManifest{DeflateRestarts: map[string][]int64{hash: {offset}}}}
	b.inflaters <- nil
	b.inflaters <- nil
	output, err := os.Create(filepath.Join(temp, "result"))
	if err != nil {
		t.Fatal(err)
	}
	defer output.Close()
	if err := b.writeIndexed(output, spec); err != nil {
		t.Fatal(err)
	}
	got := make([]byte, len(want))
	if _, err := output.ReadAt(got, 0); err != nil || !bytes.Equal(got, want) {
		t.Fatalf("incorrect reconstructed bytes: %v", err)
	}
	member.CRC32 ^= 1
	if err := b.writeIndexed(output, spec); err == nil {
		t.Fatal("wrong ZIP checksum accepted")
	}
	if err := b.writeBlob(output, spec); err == nil {
		t.Fatal("ZIP fallback accepted an incorrect checksum")
	}
	member.CRC32 ^= 1
	for _, bad := range []int64{0, 1, int64(member.CompressedSize64)} {
		b.manifest.DeflateRestarts[hash][0] = bad
		if err := b.writeIndexed(output, spec); err == nil {
			t.Fatalf("accepted invalid restart offset %d", bad)
		}
		if err := b.writeBlob(output, spec); err != nil {
			t.Fatalf("ZIP fallback after invalid offset %d: %v", bad, err)
		}
		if _, err := output.ReadAt(got, 0); err != nil || !bytes.Equal(got, want) {
			t.Fatalf("incorrect fallback bytes after invalid offset %d: %v", bad, err)
		}
	}
}

func TestVerifyIndexedOutOfOrder(t *testing.T) {
	// The first two blocks have distinct bytes.
	// Their logical positions, not the order of completion, govern the hashes.
	data := append(bytes.Repeat([]byte{1}, restartBlock), bytes.Repeat([]byte{2}, restartBlock)...)
	data = append(data, 3, 4)
	spec := bundleFile{Path: "sample", SHA256: fmt.Sprintf("%x", sha256.Sum256(data)), Size: int64(len(data))}
	crc := crc32.ChecksumIEEE(data)
	verify := func(source []byte, expected bundleFile, blocks ...indexedBlock) error {
		completed := make(chan indexedBlock, len(blocks))
		for _, b := range blocks {
			completed <- b
		}
		close(completed)
		err := verifyIndexed(bytes.NewReader(source), expected, crc, 3, completed)
		if len(completed) != 0 {
			t.Fatal("returned before workers finished")
		}
		return err
	}
	late := []indexedBlock{{index: 1}, {index: 0}, {index: 2}}
	if err := verify(data, spec, late...); err != nil {
		t.Fatal(err)
	}
	wrong := spec
	wrong.SHA256 = fmt.Sprintf("%x", sha256.Sum256(nil))
	if err := verify(data, wrong, late...); err == nil {
		t.Fatal("accepted wrong content address with valid ZIP CRC")
	}
	if err := verify(data, spec, late[:2]...); err == nil {
		t.Fatal("accepted missing worker completion")
	}
	if err := verify(data[:restartBlock-1], spec, late...); err != io.ErrUnexpectedEOF {
		t.Fatalf("short read: %v", err)
	}
	if err := verify(data, spec, indexedBlock{0, io.ErrShortWrite}, late[0], late[2]); err != io.ErrShortWrite {
		t.Fatalf("worker failure: %v", err)
	}
}
