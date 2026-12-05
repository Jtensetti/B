package main

import (
	"crypto/sha256"
	"fmt"
	"io"
	"os"
	"path/filepath"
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
