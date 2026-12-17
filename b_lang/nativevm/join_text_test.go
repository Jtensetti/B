package main

import (
	"fmt"
	"strings"
	"testing"
)

func TestJoinTextLists(t *testing.T) {
	var m machine
	for _, xs := range [][]string{nil, {""}, {"Å"}, {"", ""}, {"auto", "16", "/", "9"}, {"🎥", "", "A\u030a", "\x00", "\xff"}, strings.Split(strings.Repeat("x y  ", 1024), " ")} {
		parts := make([]any, len(xs))
		for i, s := range xs {
			parts[i] = s
		}
		for _, sep := range []string{"", " ", "::", "🎥", "\x00"} {
			want := strings.Join(xs, sep)
			for _, name := range []string{"join", "str_join"} {
				if got := m.word(name, []any{parts, sep}); got != want {
					t.Fatalf("%s of %d parts with %q", name, len(parts), sep)
				}
			}
		}
	}
}

func TestJoinValidatesElementsBeforeSeparator(t *testing.T) {
	var m machine
	observe := func(parts []any, sep any) (message string) {
		defer func() {
			if r := recover(); r != nil {
				message = fmt.Sprint(r)
			}
		}()
		m.word("join", []any{parts, sep})
		return ""
	}
	for _, xs := range [][]any{{}, {"x"}, {true}, {"A", true}} {
		want := "float64"
		if len(xs) > 0 && xs[len(xs)-1] == true {
			want = "bool"
		}
		if got := observe(xs, 3.0); !strings.Contains(got, want) {
			t.Fatalf("expected %s error, got %q", want, got)
		}
	}
}

func TestJoinAvoidsTemporaryList(t *testing.T) {
	var m machine
	parts := make([]any, 4096)
	for i := range parts {
		parts[i] = "å"
	}
	args := []any{parts, " "}
	var result any
	// Storage for the output and the returned interface only.
	n := testing.AllocsPerRun(30, func() { result = m.word("join", args) })
	if n > 2 || len(result.(string)) != len(parts)*3-1 {
		t.Fatalf("allocations per join: %g", n)
	}
}
