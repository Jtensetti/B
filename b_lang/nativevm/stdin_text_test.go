package main

import (
	"bufio"
	"bytes"
	"io"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestRegularInputKeepsBufferedBytesAndOffset(t *testing.T) {
	remaining := strings.Repeat("räksmörgås 🐝\n", 14000)
	path := filepath.Join(t.TempDir(), "input.txt")
	prefix := "skip this prefix;first line\r\n"
	if err := os.WriteFile(path, []byte(prefix+remaining), 0600); err != nil {
		t.Fatal(err)
	}
	f, err := os.Open(path)
	if err != nil {
		t.Fatal(err)
	}
	defer f.Close()
	if _, err := f.Seek(int64(len("skip this prefix;")), io.SeekStart); err != nil {
		t.Fatal(err)
	}
	reader := bufio.NewReader(f)
	if line, err := reader.ReadString('\n'); err != nil || line != "first line\r\n" || reader.Buffered() == 0 {
		t.Fatalf("expected a partially buffered line read: %q, %v", line, err)
	}
	got, err := readProgramInput(reader, f)
	if err != nil || !bytes.Equal(got, []byte(remaining)) {
		t.Fatalf("wrong remainder: %d bytes, error %v", len(got), err)
	}
	got, err = readProgramInput(reader, f)
	if err != nil || len(got) != 0 {
		t.Fatalf("second read should be empty: %d bytes, error %v", len(got), err)
	}
}

func TestGenericInputKeepsExistingBytes(t *testing.T) {
	want := []byte{0, 0x80, '\r', '\n'}
	got, err := readProgramInput(bufio.NewReader(bytes.NewReader(want)), nil)
	if err != nil || !bytes.Equal(got, want) {
		t.Fatalf("generic reader changed: %q, %v", got, err)
	}
}
