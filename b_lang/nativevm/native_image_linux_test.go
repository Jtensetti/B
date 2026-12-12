//go:build bee_native_cabi && linux && (amd64 || arm64) && cgo

package main

import (
	"os"
	"path/filepath"
	"testing"
)

func TestEmbeddedHiveUsesCheckedDescriptor(t *testing.T) {
	dir := t.TempDir()
	t.Setenv("BPACK_CACHE", filepath.Join(dir, "cache"))
	previous := nativeLibraryDir
	defer func() { nativeLibraryDir = previous }()
	launcher, err := os.CreateTemp(dir, "launcher")
	if err != nil {
		t.Fatal(err)
	}
	defer launcher.Close()
	path := filepath.Join(dir, "app")
	comb := []byte(`{"schema":"bir","version":2,"language_edition":"0.39-preview","statements":[]}`)
	writeNativeHive(path, "0.39-preview", map[string][]byte{"app.comb": comb}, launcher, false, false)
	exe, err := os.Open(path)
	if err != nil {
		t.Fatal(err)
	}
	defer exe.Close()
	if !embeddedNativeHive(exe) {
		t.Fatal("expected native Hive")
	}
	if err := os.Remove(path); err != nil {
		t.Fatal(err)
	}
	if status := runEmbeddedNativeHive(exe, nil); status != 0 {
		t.Fatalf("unlinked Hive exited %d", status)
	}
}
