package main

import (
	"bufio"
	"bytes"
	"errors"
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

func TestStreamInputPreservesBufferedBinaryAndTerminalError(t *testing.T) {
	for _, broken := range []bool{false, true} {
		const prefix = "13\r\n"
		payload := bytes.Repeat([]byte{0, '\n', 0x80, 0xff, '\r'}, 1<<19)
		stream := append([]byte(prefix), payload...)
		input, writer := io.Pipe()
		problem := errors.New("producer stopped")
		wrote := make(chan error, 1)
		go func() {
			_, err := writer.Write(stream)
			if broken {
				writer.CloseWithError(problem)
			} else {
				writer.Close()
			}
			wrote <- err
		}()
		reader := bufio.NewReader(input)
		line, err := reader.ReadString('\n')
		if err != nil || line != prefix || reader.Buffered() == 0 {
			input.Close()
			t.Fatalf("expected a buffered header: %q, %v", line, err)
		}
		got, err := readChunkedInput(reader)
		if !bytes.Equal(got, payload) || (!broken && err != nil) || (broken && !errors.Is(err, problem)) {
			input.Close()
			t.Fatalf("streaming input changed: %d bytes, error %v (broken=%t)", len(got), err, broken)
		}
		if err := <-wrote; err != nil {
			t.Fatal(err)
		}
		if !broken {
			got, err := readChunkedInput(reader)
			if len(got) != 0 || err != nil {
				t.Fatalf("second stream drain should be empty: %d bytes, %v", len(got), err)
			}
		}
		input.Close()
	}
}

func TestLargeInputTextKeepsBufferedBytesAndOffset(t *testing.T) {
	remaining := strings.Repeat("räksmörgås 🐝\x00\xff\n", 140000)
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
	hint, pipe := inputCapacityHint(reader, f)
	if hint != len(remaining) || pipe || hint < 2<<20 {
		t.Fatalf("expected full large-file hint, got %d/%t", hint, pipe)
	}
	got, err := readProgramText(reader, f)
	if err != nil || got != remaining {
		t.Fatalf("wrong remainder: %d bytes, error %v", len(got), err)
	}
	got, err = readProgramText(reader, f)
	if err != nil || got != "" {
		t.Fatalf("second read should be empty: %d bytes, error %v", len(got), err)
	}
}

func TestNativeInputReservesLargerRegularRemainder(t *testing.T) {
	f, err := os.Create(filepath.Join(t.TempDir(), "payload.bin"))
	if err != nil {
		t.Fatal(err)
	}
	defer f.Close()
	const skip = 33
	if _, err := f.WriteAt([]byte("header\n"), skip); err != nil {
		t.Fatal(err)
	}
	const start = skip + len("header\n")
	for _, size := range []int{80 << 20, maxNativeInput, maxNativeInput + 1} {
		if err := f.Truncate(int64(start + size)); err != nil {
			t.Fatal(err)
		}
		if _, err := f.Seek(skip, io.SeekStart); err != nil {
			t.Fatal(err)
		}
		reader := bufio.NewReader(f)
		if got, err := reader.ReadString('\n'); got != "header\n" || err != nil || reader.Buffered() == 0 {
			t.Fatalf("expected a preceding buffered read, got %q with %v", got, err)
		}
		if hint, pipe := inputCapacityHint(reader, f); hint != 0 || pipe {
			t.Fatalf("ordinary hint changed: %d, pipe %t", hint, pipe)
		}
		desired := size
		if size > maxNativeInput {
			desired = 0
		}
		if hint, pipe := boundedInputCapacityHint(reader, f, maxNativeInput); hint != desired || pipe {
			t.Fatalf("native hint returned %d (want %d), pipe %t", hint, desired, pipe)
		}
	}
}

func TestChunkedTextUsesOneJoinAcrossScalarBoundaries(t *testing.T) {
	problem := errors.New("producer stopped")
	for _, tail := range []error{nil, problem} {
		for _, size := range []int{0, 17, 4095, 4096, 4097, 2 << 20} {
			prefix := strings.Repeat("x", size)
			payload := prefix + "🐝\x00\xff\r\n" + strings.Repeat("smörgås", size/10)
			input, writer := io.Pipe()
			go func() {
				writer.Write([]byte("header\n" + payload))
				writer.CloseWithError(tail)
			}()
			r := bufio.NewReader(input)
			h, err := r.ReadString('\n')
			if h != "header\n" || err != nil {
				input.Close()
				t.Fatalf("unexpected header %q, %v", h, err)
			}
			got, err := readChunkedTextInput(r)
			input.Close()
			if got != payload || !errors.Is(err, tail) {
				t.Fatalf("size %d: changed stream (%d bytes, %v)", size, len(got), err)
			}
		}
	}
}

func TestOversizedTextKeepsBufferedPrefixAndFileRemainder(t *testing.T) {
	f, err := os.Create(filepath.Join(t.TempDir(), "large.txt"))
	if err != nil {
		t.Fatal(err)
	}
	defer f.Close()
	const head = "header\r\n"
	const lead = "räksmörgås 🐝"
	const tail = "끝"
	const length = maxInputCapacityHint + 21
	if _, err = f.WriteString(head + lead); err != nil {
		t.Fatal(err)
	}
	if _, err = f.WriteAt([]byte(tail), int64(len(head)+length-len(tail))); err != nil {
		t.Fatal(err)
	}
	if _, err = f.Seek(0, io.SeekStart); err != nil {
		t.Fatal(err)
	}
	reader := bufio.NewReader(f)
	if line, err := reader.ReadString('\n'); err != nil || line != head || reader.Buffered() == 0 {
		t.Fatalf("expected buffered remainder: %q, %v", line, err)
	}
	if hint, pipe, oversized := inputReadPlan(reader, f, maxInputCapacityHint); hint != 0 || pipe || !oversized {
		t.Fatalf("did not select oversized regular-file plan: %d/%t/%t", hint, pipe, oversized)
	}
	got, err := readProgramText(reader, f)
	if err != nil || len(got) != length || !strings.HasPrefix(got, lead) || !strings.HasSuffix(got, tail) ||
		strings.Count(got, "\x00") != length-len(lead)-len(tail) {
		t.Fatalf("changed bytes in oversized input: %d bytes, error %v", len(got), err)
	}
	if rest, err := readProgramText(reader, f); err != nil || rest != "" {
		t.Fatalf("second read should be empty: %d bytes, error %v", len(rest), err)
	}
}

func TestMemoryTextUsesBufferedRemainder(t *testing.T) {
	const header = "skip\n"
	want := strings.Repeat("🐝\x00ä\n", 1<<14)
	for _, src := range []io.Reader{strings.NewReader(header + want), bytes.NewReader([]byte(header + want)), bytes.NewBufferString(header + want)} {
		in := bufio.NewReader(src)
		if got, err := in.ReadString('\n'); got != header || err != nil || in.Buffered() == 0 {
			t.Fatal("expected a buffered remainder")
		}
		if n, pipe, over := inputReadPlan(in, src, int64(len(want))); n != len(want) || pipe || over {
			t.Fatalf("%T: wrong text plan %d %v %v", src, n, pipe, over)
		}
		if n, _, over := inputReadPlan(in, src, int64(len(want)-1)); n != 0 || !over {
			t.Fatal("hint exceeded its ceiling")
		}
		if s, err := readProgramText(in, src); s != want || err != nil {
			t.Fatalf("%T: wrong remainder %d %v", src, len(s), err)
		}
		if rest, err := readProgramText(in, src); rest != "" || err != nil {
			t.Fatalf("%T: input consumed twice", src)
		}
	}
}
