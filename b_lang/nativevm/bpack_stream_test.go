package main

import (
	"archive/zip"
	"bytes"
	"crypto/sha256"
	"errors"
	"io"
	"testing"
	"testing/iotest"
)

type shortArchiveWriter struct{}

func (shortArchiveWriter) Write(b []byte) (int, error) { return len(b) - 1, nil }

func TestStreamStored(t *testing.T) {
	for _, size := range []int{0, 1, 7, 8, 9, 24, 129, 1048587} {
		data := bytes.Repeat([]byte("abcdefg"), size/7+1)[:size]
		var dst bytes.Buffer
		block := 8
		if size > 1024 {
			block = 128 << 10
		}
		n, sum, err := streamStored(&dst, iotest.DataErrReader(bytes.NewReader(data)), make([]byte, block))
		expected := sha256.Sum256(data)
		if err != nil || n != int64(size) || !bytes.Equal(dst.Bytes(), data) || !bytes.Equal(sum, expected[:]) {
			t.Fatal(size, n, err)
		}
	}
	fail := errors.New("source failure")
	_, _, err := streamStored(io.Discard, io.MultiReader(bytes.NewBufferString("abcd"), iotest.ErrReader(fail)), make([]byte, 2))
	if !errors.Is(err, fail) {
		t.Fatal(err)
	}
	_, _, err = streamStored(shortArchiveWriter{}, bytes.NewBufferString("abc"), make([]byte, 2))
	if err != io.ErrShortWrite {
		t.Fatal(err)
	}
}

func TestStreamStoredCorruptZip(t *testing.T) {
	var raw bytes.Buffer
	w := zip.NewWriter(&raw)
	f, err := w.CreateHeader(&zip.FileHeader{Name: "body", Method: zip.Store})
	if err != nil {
		t.Fatal(err)
	}
	if _, err = f.Write(make([]byte, 2<<20)); err != nil {
		t.Fatal(err)
	}
	if err = w.Close(); err != nil {
		t.Fatal(err)
	}
	z, err := zip.NewReader(bytes.NewReader(raw.Bytes()), int64(raw.Len()))
	if err != nil {
		t.Fatal(err)
	}
	offset, err := z.File[0].DataOffset()
	if err != nil {
		t.Fatal(err)
	}
	raw.Bytes()[offset+1111111] ^= 1
	src, err := z.File[0].Open()
	if err != nil {
		t.Fatal(err)
	}
	defer src.Close()
	_, _, err = streamStored(io.Discard, src, make([]byte, 128<<10))
	if !errors.Is(err, zip.ErrChecksum) {
		t.Fatal(err)
	}
}
