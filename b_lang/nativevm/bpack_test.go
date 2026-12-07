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

func TestDistinctTargetsShareVerifiedObjectsAndRepairDamagedBytes(t *testing.T) {
	b, target := newTestBundle(t, "original", runtime.GOOS)
	first := target.Files[0]
	alias := first
	alias.Path = "lib/also-used"
	cache := t.TempDir()
	probe := filepath.Join(cache, "probe")
	if err := os.WriteFile(probe, nil, 0600); err != nil {
		t.Fatal(err)
	}
	if err := os.Link(probe, probe+".link"); err != nil {
		t.Skip("filesystem does not support hard links:", err)
	}
	for _, mode := range []string{"new", "damaged"} {
		t.Run(mode, func(t *testing.T) {
			objects := t.TempDir()
			object := filepath.Join(objects, first.SHA256+".x")
			if mode == "damaged" {
				if err := os.WriteFile(object, []byte("damaged!"), first.mode()); err != nil {
					t.Fatal(err)
				}
			}
			roots := []string{t.TempDir(), t.TempDir()}
			var wg sync.WaitGroup
			for _, root := range roots {
				wg.Add(1)
				go func(root string) {
					defer wg.Done()
					if _, err := b.prepare(root, objects, []bundleFile{first, alias}); err != nil {
						t.Error(err)
					}
				}(root)
			}
			wg.Wait()
			data, err := os.ReadFile(object)
			if err != nil || string(data) != "original" {
				t.Fatalf("shared object contains %q: %v", data, err)
			}
			published, err := os.Stat(object)
			if err != nil {
				t.Fatal(err)
			}
			for _, root := range roots {
				for _, spec := range []bundleFile{first, alias} {
					st, err := os.Stat(filepath.Join(root, filepath.FromSlash(spec.Path)))
					if err != nil || !os.SameFile(st, published) {
						t.Fatalf("target %s failed to share %s: %v", root, spec.Path, err)
					}
				}
			}
		})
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

func TestValidateTreeNamesMissingMembers(t *testing.T) {
	root := t.TempDir()
	files := map[string]bundleFile{
		"hosts/go-0":    {Path: "hosts/go-0"},
		"node/bin/node": {Path: "node/bin/node"},
	}
	for i := 0; i < 10; i++ {
		_, err := validateTree(root, files)
		if err == nil || err.Error() != `cached target is incomplete: missing "hosts/go-0", "node/bin/node"` {
			t.Fatalf("want actionable path, got %v", err)
		}
	}
}

func TestValidateTreeBoundsMissingMemberReport(t *testing.T) {
	root := t.TempDir()
	files := map[string]bundleFile{}
	for _, name := range []string{"a", "b", "c", "d", "e", "f", "g", "h", "i", "j", "k"} {
		files[name] = bundleFile{Path: name}
	}
	_, err := validateTree(root, files)
	if err == nil || err.Error() != "cached target is incomplete: missing \"a\", \"b\", \"c\", \"d\", \"e\", \"f\", \"g\", \"h\" (first 8 of 11)" {
		t.Fatalf("want bounded inventory, got %v", err)
	}
}
