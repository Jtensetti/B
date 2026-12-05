package main

import (
	"bufio"
	"bytes"
	"io"
	"math/rand"
	"strings"
	"testing"
	"unicode/utf8"
)

func TestCountLineRunesMatchesReadStringAndLeavesNextLine(t *testing.T) {
	fixtures := [][]byte{
		nil, []byte("\n"), []byte("\r\r\n"),
		[]byte(strings.Repeat("x", 15) + "🙂\r\nsecond\n"),
		[]byte(strings.Repeat("x", 30) + "Å日本🙂" + strings.Repeat("\r", 60000) + "\nsecond\n"),
		[]byte(strings.Repeat("x", 14) + "\xf0\x9f\nsecond\n"),
		[]byte(strings.Repeat("x", 16) + "\xe2\r"),
	}
	rng := rand.New(rand.NewSource(14175))
	for i := range 200 {
		data := make([]byte, i+16)
		_, _ = rng.Read(data)
		fixtures = append(fixtures, data)
	}
	for i, data := range fixtures {
		for _, size := range []int{16, 17, 29, 128, 4096} {
			ordinary := bufio.NewReaderSize(bytes.NewReader(data), size)
			line, _ := ordinary.ReadString('\n')
			left, _ := io.ReadAll(ordinary)
			streamed := bufio.NewReaderSize(bytes.NewReader(data), size)
			got := countLineRunes(streamed)
			rest, _ := io.ReadAll(streamed)
			want := utf8.RuneCountInString(strings.TrimRight(line, "\r\n"))
			if got != want || !bytes.Equal(left, rest) {
				t.Fatalf("case %d buffer %d: want %d/%d remaining bytes, got %d/%d", i, size, want, len(left), got, len(rest))
			}
		}
	}
}

func TestCountLineRunesReportsErrorsAfterAFragment(t *testing.T) {
	defer func() {
		failure, ok := recover().(fault)
		if !ok || !strings.Contains(failure.msg, "E_IO: fixture interruption") {
			t.Fatalf("unexpected input failure: %v", failure)
		}
	}()
	input := bufio.NewReader(io.MultiReader(strings.NewReader(strings.Repeat("x", 7000)), textReadFailure{}))
	countLineRunes(input)
}
