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

func TestPreviewTextReaderSwitchesBuffersWithoutLeakingPendingBytes(t *testing.T) {
	input := "\ufeff" + strings.Repeat("🐝\r\nMalmö\r", 6000) + "\r\n"
	expect := strings.ReplaceAll(strings.ReplaceAll(input, "\r\n", "\n"), "\r", "\n")
	reader := &previewTextReader{source: iotest.HalfReader(strings.NewReader(input))}
	var out strings.Builder
	small, large := make([]byte, 17), make([]byte, previewTextBlockSize+64)
	for i := 0; ; i++ {
		dst := small
		if i%2 == 1 {
			dst = large
		}
		n, err := reader.Read(dst)
		out.Write(dst[:n])
		for j := range dst {
			dst[j] = 0xff // A subsequent read must not retain caller-owned bytes.
		}
		if err == io.EOF {
			break
		}
		if err != nil {
			t.Fatal(err)
		}
	}
	if out.String() != expect {
		t.Fatal("output changed when alternating small and large read destinations")
	}
	for _, bad := range []string{"\xff", "\xf0\x9f\x90", "\xe2\n"} {
		r := &previewTextReader{source: strings.NewReader(strings.Repeat("a", previewTextBlockSize-1) + bad)}
		for {
			_, err := r.Read(large)
			if err == nil {
				continue
			}
			if !errors.Is(err, errInputUTF8) {
				t.Fatalf("bad UTF-8 suffix %q: %v", bad, err)
			}
			break
		}
	}
}
