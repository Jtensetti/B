package main

import (
	"crypto/sha256"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"runtime"
	"strings"
	"testing"
)

func TestReceiptStageRetainsApprovedBytes(t *testing.T) {
	original := filepath.Join(t.TempDir(), "backup.hive")
	approved := []byte("receipt fixture: revision one")
	if err := os.WriteFile(original, approved, 0600); err != nil {
		t.Fatal(err)
	}
	source, err := os.Open(original)
	if err != nil {
		t.Fatal(err)
	}
	defer source.Close()

	receipt := fmt.Sprintf("%x", sha256.Sum256(approved))
	stage, err := stagePinnedFile(source, receipt)
	if err != nil {
		t.Fatal(err)
	}
	defer os.Remove(stage.Name())
	defer stage.Close()

	if err := os.WriteFile(original, []byte("receipt fixture: revision two"), 0600); err != nil {
		t.Fatal(err)
	}
	kept, err := io.ReadAll(io.NewSectionReader(stage, 0, int64(len(approved))))
	if err != nil || string(kept) != string(approved) {
		t.Fatalf("private stage returned %q, %v", kept, err)
	}
	stale, err := stagePinnedFile(source, receipt)
	if stale != nil {
		stale.Close()
		os.Remove(stale.Name())
		t.Fatal("changed input produced a verified stage")
	}
	if err == nil || !strings.Contains(err.Error(), "SHA-256 mismatch") {
		t.Fatalf("changed input should fail receipt verification: %v", err)
	}
}

func TestLargeReceiptStageAuthenticatesTheFinalBlock(t *testing.T) {
	dir := t.TempDir()
	stageDir := t.TempDir()
	for _, variable := range []string{"TMPDIR", "TMP", "TEMP"} {
		t.Setenv(variable, stageDir)
	}
	source, err := os.Create(filepath.Join(dir, "large.hive"))
	if err != nil {
		t.Fatal(err)
	}
	defer source.Close()
	const size = 33<<20 + 17
	if err := source.Truncate(size); err != nil {
		t.Fatal(err)
	}
	tail := []byte{0x17, 0x80, 0xff}
	if _, err := source.WriteAt(tail, size-int64(len(tail))); err != nil {
		t.Fatal(err)
	}
	hash := sha256.New()
	if _, err := io.Copy(hash, io.NewSectionReader(source, 0, size)); err != nil {
		t.Fatal(err)
	}
	receipt := fmt.Sprintf("%x", hash.Sum(nil))
	stage, err := stagePinnedFile(source, receipt)
	if err != nil {
		t.Fatal(err)
	}
	defer os.Remove(stage.Name())
	defer stage.Close()
	if err := verifyFileDigest(stage, receipt); err != nil {
		t.Fatal(err)
	}

	if _, err := source.WriteAt([]byte{0}, size-1); err != nil {
		t.Fatal(err)
	}
	stale, err := stagePinnedFile(source, receipt)
	if stale != nil {
		stale.Close()
		os.Remove(stale.Name())
		t.Fatal("changed input produced a verified stage")
	}
	if err == nil || !strings.Contains(err.Error(), "SHA-256 mismatch") {
		t.Fatalf("changed final block should fail receipt verification: %v", err)
	}
	entries, err := os.ReadDir(stageDir)
	if err != nil || len(entries) != 1 || entries[0].Name() != filepath.Base(stage.Name()) {
		t.Fatalf("unexpected staged files: %v, %v", entries, err)
	}
}

func TestPinnedStageAcrossCopyBoundaries(t *testing.T) {
	old := runtime.GOMAXPROCS(0)
	defer runtime.GOMAXPROCS(old)
	dir := t.TempDir()
	path := filepath.Join(dir, "boundary.hive")
	data := make([]byte, (1<<20)+1)
	data[0], data[512<<10], data[1<<20] = 1, 2, 3
	for _, procs := range []int{1, 2} {
		runtime.GOMAXPROCS(procs)
		for _, size := range []int{1<<20 - 1, 1 << 20, 1<<20 + 1} {
			prefix := data[:size]
			if err := os.WriteFile(path, prefix, 0600); err != nil {
				t.Fatal(err)
			}
			digest := fmt.Sprintf("%x", sha256.Sum256(prefix))
			stage, err := stagePinnedHive(path, digest)
			if err != nil {
				t.Fatal(err)
			}
			err = verifyFileDigest(stage, digest)
			stage.Close()
			os.Remove(stage.Name())
			if err != nil {
				t.Fatalf("procs=%d size=%d: %v", procs, size, err)
			}
		}
	}
}
