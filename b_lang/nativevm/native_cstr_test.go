package main

import (
	"strings"
	"testing"
)

func TestNativeCStringContract(t *testing.T) {
	for _, test := range []struct {
		input string
		want  string
	}{
		{"", ""},
		{"vad är klockan? 🍯", ""},
		{"SELECT 1;\x00SELECT 2", "embedded NUL"},
		{string([]byte{0xff}), "valid UTF-8"},
	} {
		got := nativeCStringProblem(test.input)
		if (test.want == "" && got != "") || !strings.Contains(got, test.want) {
			t.Fatalf("nativeCStringProblem(%q) = %q, want %q", test.input, got, test.want)
		}
	}
}
