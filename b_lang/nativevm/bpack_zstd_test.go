package main

import (
	"bytes"
	"errors"
	"io"
	"os"
	"testing"
)

func TestZstdMembersDoNotShareActiveOrClosedStreams(t *testing.T) {
	// Single-segment frame containing one raw block with one byte.
	frame := func(value byte) *bytes.Reader {
		return bytes.NewReader([]byte{0x28, 0xb5, 0x2f, 0xfd, 0x20, 1, 9, 0, 0, value})
	}
	pool := make(zstdDecoders, 1)
	left := pool.open(frame('a'))
	right := pool.open(frame('b'))
	for _, entry := range []struct {
		reader io.ReadCloser
		want   string
	}{{left, "a"}, {right, "b"}} {
		data, err := io.ReadAll(entry.reader)
		if string(data) != entry.want || err != nil {
			t.Fatalf("read %q: %v", data, err)
		}
		if err := entry.reader.Close(); err != nil {
			t.Fatal(err)
		}
	}
	next := pool.open(frame('c'))
	defer next.Close()
	if _, err := left.Read(make([]byte, 1)); !errors.Is(err, os.ErrClosed) {
		t.Fatalf("previous member still usable: %v", err)
	}
	data, err := io.ReadAll(next)
	if string(data) != "c" || err != nil {
		t.Fatalf("read after reuse %q: %v", data, err)
	}
}
