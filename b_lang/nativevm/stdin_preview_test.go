package main

import (
	"errors"
	"io"
	"strings"
	"testing"
	"testing/iotest"
)

func TestPreviewTextReaderValidatesAndNormalizesFragmentedInput(t *testing.T) {
	for _, tc := range []struct {
		in, want string
		invalid  bool
	}{
		{"\ufeffMalmö\r\nLund\r🐝\r\r\n", "\ufeffMalmö\nLund\n🐝\n\n", false},
		{"\r\n", "\n", false},
		{"\r", "\n", false},
		{"\n\r", "\n\n", false},
		{"", "", false},
		{"\xff", "", true},
		{"A\xf0\x9f\x90", "", true},
		{"\xe2\x80\n", "", true},
		{"\xe2\x82\xac", "€", false},
		{strings.Repeat("a", 32767) + "\r\n🐝", strings.Repeat("a", 32767) + "\n🐝", false},
		{strings.Repeat("a", 32767) + "🐝\r\n", strings.Repeat("a", 32767) + "🐝\n", false},
	} {
		for _, r := range []io.Reader{strings.NewReader(tc.in), iotest.OneByteReader(strings.NewReader(tc.in)), iotest.DataErrReader(strings.NewReader(tc.in))} {
			got, err := io.ReadAll(&previewTextReader{source: r})
			if tc.invalid {
				if !errors.Is(err, errInputUTF8) {
					t.Fatalf("invalid input %q: %v", tc.in, err)
				}
			} else if err != nil || string(got) != tc.want {
				t.Fatalf("input length %d, got %d bytes: %v", len(tc.in), len(got), err)
			}
		}
	}
}
