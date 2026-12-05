package main

import (
	"crypto/sha256"
	"fmt"
	"os"
	"path/filepath"
	"runtime"
	"strings"
	"testing"
)

func TestCombineSelectsLocalTargetAndPreservesPreviousOutputOnFailure(t *testing.T) {
	local, _ := newTestBundle(t, "native", runtime.GOOS)
	foreignOS := "linux"
	if runtime.GOOS == "linux" {
		foreignOS = "darwin"
	}
	other, _ := newTestBundle(t, "other", foreignOS)
	out := filepath.Join(t.TempDir(), "multi.bpack")
	if err := combineBundles(out, []string{other.zip.Name(), local.zip.Name()}); err != nil {
		t.Fatal(err)
	}
	b, err := openBundle(out)
	if err != nil {
		t.Fatal(err)
	}
	target, err := b.selectTarget()
	if err != nil || target.OS != runtime.GOOS || len(b.manifest.Targets) != 2 {
		t.Fatalf("unexpected selection %v, %v", target, err)
	}
	b.zip.Close()
	before, err := os.ReadFile(out)
	if err != nil {
		t.Fatal(err)
	}
	if err := combineBundles(out, []string{local.zip.Name(), local.zip.Name()}); err == nil {
		t.Fatal("duplicate platform accepted")
	}
	after, err := os.ReadFile(out)
	if err != nil || sha256.Sum256(before) != sha256.Sum256(after) {
		t.Fatal("unsuccessful combination replaced output")
	}
}

func TestPinnedCombineRequiresEveryReceiptAndNeverReplacesOutput(t *testing.T) {
	dir := t.TempDir()
	stage := t.TempDir()
	for _, variable := range []string{"TMPDIR", "TMP", "TEMP"} {
		t.Setenv(variable, stage)
	}
	out := filepath.Join(dir, "universal.hive")
	first := writeTestBundle(t, []byte("first delivery"), "linux", "app")
	second := writeTestBundle(t, []byte("second delivery"), "darwin", "app")
	receipt := func(file string) string {
		t.Helper()
		raw, err := os.ReadFile(file)
		if err != nil {
			t.Fatal(err)
		}
		return fmt.Sprintf("%x", sha256.Sum256(raw))
	}
	firstHash, secondHash := receipt(first), receipt(second)
	args := []string{"--expect-sha256", firstHash, first, "--expect-sha256", secondHash, second}
	bad := append([]string(nil), args...)
	bad[4] = firstHash
	if err := combineBundles(out, bad); err == nil || !strings.Contains(err.Error(), "SHA-256 mismatch") {
		t.Fatalf("wrong second receipt not rejected: %v", err)
	}
	if err := combineBundles(out, args[:len(args)-2]); err == nil {
		t.Fatal("allowed an input without its own receipt")
	}
	if _, err := os.Lstat(out); !os.IsNotExist(err) {
		t.Fatalf("output was prematurely published: %v", err)
	}
	if err := combineBundles(out, args); err != nil {
		t.Fatal(err)
	}
	published := receipt(out)
	if err := combineBundles(out, args); err == nil || !strings.Contains(err.Error(), "new path") {
		t.Fatalf("allowed replacement of published output: %v", err)
	}
	if receipt(out) != published || receipt(first) != firstHash || receipt(second) != secondHash {
		t.Fatal("original archive changed")
	}
	manifest, count, err := inspectHiveManifest(out, true, false, published)
	if err != nil || len(manifest.Targets) != 2 || count != 2 {
		t.Fatalf("invalid result: %v %d %v", manifest, count, err)
	}
	left, err := os.ReadDir(stage)
	if err != nil || len(left) != 0 {
		t.Fatalf("staging files left behind: %v %v", left, err)
	}
}
