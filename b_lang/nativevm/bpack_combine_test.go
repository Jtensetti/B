package main

import (
	"archive/zip"
	"bytes"
	"crypto/sha256"
	"encoding/json"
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

func TestCombineVerifiesLargeMembersWithoutChangingOrder(t *testing.T) {
	dir := t.TempDir()
	first, second := bytes.Repeat([]byte{25}, 2<<20), bytes.Repeat([]byte{20}, 3<<20)
	firstHash, secondHash := fmt.Sprintf("%x", sha256.Sum256(first)), fmt.Sprintf("%x", sha256.Sum256(second))
	edit := func(name string, corrupt bool) string {
		t.Helper()
		path := filepath.Join(dir, name)
		f, err := os.Create(path)
		if err != nil {
			t.Fatal(err)
		}
		z := zip.NewWriter(f)
		files := []bundleFile{
			{Path: "app", SHA256: firstHash, Size: int64(len(first)), Executable: true},
			{Path: "app-alias", SHA256: firstHash, Size: int64(len(first)), Executable: true},
			{Path: "data", SHA256: secondHash, Size: int64(len(second))},
		}
		m := bundleManifest{Format: "bpack", Version: 1, Edition: "0.37",
			Targets: []bundleTarget{{OS: "linux", Arch: runtime.GOARCH, Entry: "app", Files: files}}}
		mf, err := z.Create("bpack.json")
		if err != nil {
			t.Fatal(err)
		}
		if err = json.NewEncoder(mf).Encode(m); err != nil {
			t.Fatal(err)
		}
		for i, file := range []struct {
			hash string
			data []byte
		}{{firstHash, first}, {secondHash, second}} {
			dst, err := z.CreateHeader(&zip.FileHeader{Name: "blobs/" + file.hash, Method: zip.Store})
			if err != nil {
				t.Fatal(err)
			}
			if corrupt && i == 1 {
				file.data = bytes.Clone(file.data)
				file.data[len(file.data)-1] ^= 1 // ZIP CRC correct, content address wrong.
			}
			if _, err := dst.Write(file.data); err != nil {
				t.Fatal(err)
			}
		}
		if err := z.Close(); err != nil {
			t.Fatal(err)
		}
		if err := f.Close(); err != nil {
			t.Fatal(err)
		}
		return path
	}
	digest := func(f string) string {
		t.Helper()
		b, err := os.ReadFile(f)
		if err != nil {
			t.Fatal(err)
		}
		return fmt.Sprintf("%x", sha256.Sum256(b))
	}
	a, corrupt := edit("good.hive", false), edit("corrupt.hive", true)
	b := writeTestBundle(t, []byte("second-platform"), "windows", "app.exe")
	assemble := func(output, src string) error {
		return combineBundles(output, []string{"--expect-sha256", digest(src), src, "--expect-sha256", digest(b), b})
	}
	out := filepath.Join(dir, "combined.hive")
	if err := assemble(out, a); err != nil {
		t.Fatal(err)
	}
	saved := digest(out)
	z, err := zip.OpenReader(out)
	if err != nil {
		t.Fatal(err)
	}
	if len(z.File) != 4 || z.File[0].Name != "blobs/"+firstHash || z.File[1].Name != "blobs/"+secondHash {
		t.Fatal("combination changed member order or failed to deduplicate aliases")
	}
	z.Close()
	refused := filepath.Join(dir, "must-not-publish.hive")
	if err := assemble(refused, corrupt); err == nil || !strings.Contains(err.Error(), "checksum mismatch: data") {
		t.Fatalf("wrong content address was not rejected: %v", err)
	}
	if _, err := os.Lstat(refused); !os.IsNotExist(err) || digest(out) != saved {
		t.Fatal("bad input published any output")
	}
}
