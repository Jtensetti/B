package main

import (
	"crypto/sha256"
	"os"
	"path/filepath"
	"runtime"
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
