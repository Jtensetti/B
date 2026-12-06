package main

import (
	"slices"
	"testing"
)

func TestDiffNativeExampleLinesPreservesOrderAndDuplicates(t *testing.T) {
	got := diffNativeExampleLines("kept\nrepeat\nrepeat\nremoved\n", "kept\ninserted\nrepeat\n")
	if !got.BytesChanged || !slices.Equal(got.Added, []nativeExampleLine{{2, "inserted"}}) ||
		!slices.Equal(got.Removed, []nativeExampleLine{{3, "repeat"}, {4, "removed"}}) {
		t.Fatalf("unexpected line changes: %+v", got)
	}
	for _, tc := range []struct {
		before, after string
		changed       bool
	}{
		{"one\ntwo\n", "two\none\n", true},
		{"one\ntwo\n", "one\ntwo", true},
		{"one\ntwo\n", "one\ntwo\n", false},
	} {
		got = diffNativeExampleLines(tc.before, tc.after)
		if got.BytesChanged != tc.changed || len(got.Added) != 0 || len(got.Removed) != 0 {
			t.Fatalf("exact byte change reported as changed lines: %+v", got)
		}
	}
}
