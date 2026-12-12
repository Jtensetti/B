package main

import (
	"archive/zip"
	"bytes"
	"compress/flate"
	"crypto/sha256"
	"fmt"
	"hash/crc32"
	"io"
	"os"
	"path/filepath"
	"testing"
)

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
