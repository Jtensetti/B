package main

import (
	"archive/zip"
	"crypto/sha256"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"runtime"
	"sync"
	"testing"
)

func newTestBundle(t *testing.T, data string, targetOS string) (*bundle, *bundleTarget) {
	t.Helper()
	b, err := openBundle(writeTestBundle(t, []byte(data), targetOS, "bin/start"))
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { b.zip.Close() })
	return b, &b.manifest.Targets[0]
}

func writeTestBundle(t *testing.T, data []byte, targetOS, entry string) string {
	t.Helper()
	h := fmt.Sprintf("%x", sha256.Sum256(data))
	files := []bundleFile{{Path: entry, SHA256: h, Size: int64(len(data)), Executable: true}}
	manifest := bundleManifest{Format: "bpack", Version: 1, Edition: "0.37", Targets: []bundleTarget{{OS: targetOS, Arch: runtime.GOARCH, Entry: entry, Files: files}}}
	archive := filepath.Join(t.TempDir(), "system.bpack")
	f, err := os.Create(archive)
	if err != nil {
		t.Fatal(err)
	}
	z := zip.NewWriter(f)
	m, err := z.Create("bpack.json")
	if err != nil {
		t.Fatal(err)
	}
	if err = json.NewEncoder(m).Encode(manifest); err != nil {
		t.Fatal(err)
	}
	body, err := z.Create("blobs/" + h)
	if err != nil {
		t.Fatal(err)
	}
	if _, err = body.Write(data); err != nil {
		t.Fatal(err)
	}
	if err = z.Close(); err != nil {
		t.Fatal(err)
	}
	if err = f.Close(); err != nil {
		t.Fatal(err)
	}
	return archive
}

func TestBundleConcurrentMaterializationAndSameSizeChange(t *testing.T) {
	b, target := newTestBundle(t, "original", runtime.GOOS)
	files, err := b.validateFiles(target)
	if err != nil {
		t.Fatal(err)
	}
	cache := t.TempDir()
	t.Setenv("BPACK_CACHE", cache)
	var wg sync.WaitGroup
	for i := 0; i < 8; i++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			_, err := b.materialize(target, files)
			if err != nil {
				t.Error(err)
			}
		}()
	}
	wg.Wait()
	dir, err := b.materialize(target, files)
	if err != nil {
		t.Fatal(err)
	}
	objects, err := os.ReadDir(filepath.Join(cache, "objects"))
	if err != nil || len(objects) != 1 {
		t.Fatalf("expected one object, got %v, %v", objects, err)
	}
	file := filepath.Join(dir, filepath.FromSlash(target.Entry))
	info, err := os.Stat(file)
	if err != nil {
		t.Fatal(err)
	}
	if err = os.Chmod(file, 0700); err != nil {
		t.Fatal(err)
	}
	if err = os.WriteFile(file, []byte("modified"), 0700); err != nil {
		t.Fatal(err)
	}
	if err = os.Chmod(file, info.Mode()); err != nil {
		t.Fatal(err)
	}
	if err = os.Chtimes(file, info.ModTime(), info.ModTime()); err != nil {
		t.Fatal(err)
	}
	if _, err = b.materialize(target, files); err == nil {
		t.Fatal("altered cached code accepted")
	}
}

func TestBundleRejectsUnexpectedFilesAndIncompatibleTarget(t *testing.T) {
	b, target := newTestBundle(t, "source", "different-os")
	if _, err := b.selectTarget(); err == nil {
		t.Fatal("foreign executable selected")
	}
	files, err := b.validateFiles(target)
	if err != nil {
		t.Fatal(err)
	}
	t.Setenv("BPACK_CACHE", t.TempDir())
	dir, err := b.materialize(target, files)
	if err != nil {
		t.Fatal(err)
	}
	if err = os.WriteFile(filepath.Join(dir, "module.py"), []byte("pass"), 0600); err != nil {
		t.Fatal(err)
	}
	if _, err = b.materialize(target, files); err == nil {
		t.Fatal("unexpected code in cached target accepted")
	}
	target.Files[0].Path = "../outside"
	if _, err = b.validateFiles(target); err == nil {
		t.Fatal("nonlocal path accepted")
	}
}

func TestBundleFallbackOrdering(t *testing.T) {
	portable := bundleTarget{OS: "any", Arch: "any", Entry: "@bir"}
	native := bundleTarget{OS: runtime.GOOS, Arch: runtime.GOARCH, Entry: "program"}
	for _, targets := range [][]bundleTarget{{portable, native}, {native, portable}, {portable}} {
		b := bundle{manifest: bundleManifest{Targets: targets}}
		selected, err := b.selectTarget()
		if err != nil {
			t.Fatal(err)
		}
		if len(targets) > 1 && selected.Entry != "program" {
			t.Fatal("portable fallback displaced native target")
		}
	}
}
