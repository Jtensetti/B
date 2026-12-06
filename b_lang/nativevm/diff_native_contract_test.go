package main

import (
	"bytes"
	"crypto/sha256"
	"debug/elf"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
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

func TestDiffNativeContractSelectsOnePinnedPlatform(t *testing.T) {
	dir := t.TempDir()
	cache := filepath.Join(dir, "cache")
	t.Setenv("BPACK_CACHE", cache)
	amd := testRecoveredHiveContent(t, "same amd source", "amd64", elf.EM_X86_64, 0, "example bill() == 25\n")
	arm := testRecoveredHiveContent(t, "same arm source", "arm64", elf.EM_AARCH64, 0, "example bill() == 25\n")
	newArm := testRecoveredHiveContent(t, "same arm source", "arm64", elf.EM_AARCH64, 1, "example bill() == 12\n")
	digest := func(f string) string {
		t.Helper()
		raw, err := os.ReadFile(f)
		if err != nil {
			t.Fatal(err)
		}
		return fmt.Sprintf("%x", sha256.Sum256(raw))
	}
	join := func(name, second string) string {
		t.Helper()
		out := filepath.Join(dir, name)
		if err := combineBundles(out, []string{"--expect-sha256", digest(amd), amd,
			"--expect-sha256", digest(second), second}); err != nil {
			t.Fatal(err)
		}
		return out
	}
	before, after := join("old.hive", arm), join("new.hive", newArm)
	pins := []string{"--expect-before-sha256", digest(before), "--expect-after-sha256", digest(after), before, after}
	for _, tc := range []struct {
		arch string
		code int
		same bool
	}{{"amd64", 0, true}, {"arm64", 3, false}} {
		flags := []string{"--show-example-lines", "--require-same", "--target", "linux/" + tc.arch}
		var out bytes.Buffer
		code, err := diffNativeContract(append(flags, pins...), &out)
		var report struct {
			Same    bool                   `json:"same_sealed_contract"`
			Before  nativeContractIdentity `json:"before"`
			After   nativeContractIdentity `json:"after"`
			Changes nativeExampleDelta     `json:"example_lines"`
		}
		if err != nil || code != tc.code || json.Unmarshal(out.Bytes(), &report) != nil ||
			report.Same != tc.same || report.Before.Target != "linux/"+tc.arch || report.After.Target != report.Before.Target ||
			report.Changes.BytesChanged == tc.same {
			t.Fatalf("unexpected %s decision: rc=%d %s %v", tc.arch, code, out.String(), err)
		}
	}
	wrong := slices.Clone(pins)
	wrong[3] = digest(before)
	var out bytes.Buffer
	for _, args := range [][]string{
		pins,
		append([]string{"--target", "linux/arm64"}, wrong...),
		append([]string{"--target", "windows/amd64"}, pins...),
		append([]string{"--target", "linux/amd64", "--target", "linux/arm64"}, pins...),
		{"--target", "linux/arm64", "--expect-before-sha256", digest(amd),
			"--expect-after-sha256", digest(after), amd, after},
	} {
		if code, err := diffNativeContract(args, &out); code != 1 || err == nil || out.Len() != 0 {
			t.Fatalf("invalid comparison gave output: rc=%d %s %v", code, out.String(), err)
		}
	}
	if _, err := os.Stat(cache); !os.IsNotExist(err) || digest(before) != pins[1] || digest(after) != pins[3] {
		t.Fatal("inspection started a cache or changed a snapshot")
	}
}
