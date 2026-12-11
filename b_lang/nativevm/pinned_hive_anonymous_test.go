//go:build linux || darwin

package main

import (
	"crypto/sha256"
	"fmt"
	"os"
	"path/filepath"
	"testing"
)

func TestAnonymousLaunchStageAuthenticatesAnUnlinkedCopy(t *testing.T) {
	dir := t.TempDir()
	stageDir := t.TempDir()
	for _, variable := range []string{"TMPDIR", "TMP", "TEMP"} {
		t.Setenv(variable, stageDir)
	}
	payload := []byte("pinned archive copy fixture")
	name := filepath.Join(dir, "approved.hive")
	if err := os.WriteFile(name, payload, 0600); err != nil {
		t.Fatal(err)
	}
	digest := fmt.Sprintf("%x", sha256.Sum256(payload))
	stage, err := stagePinnedPath(name, digest, true)
	if err != nil {
		t.Fatal(err)
	}
	defer stage.Close()

	if _, err := os.Stat(stage.Name()); !os.IsNotExist(err) {
		t.Fatalf("temporary name exposed: %v", err)
	}
	if err := os.WriteFile(name, []byte("replacement version: refused"), 0600); err != nil {
		t.Fatal(err)
	}
	if err := verifyFileDigest(stage, digest); err != nil {
		t.Fatalf("private approved descriptor changed: %v", err)
	}
	if bad, err := stagePinnedPath(name, digest, true); err == nil || bad != nil {
		if bad != nil {
			bad.Close()
		}
		t.Fatalf("old receipt accepted replacement: %v", err)
	}
	files, err := os.ReadDir(stageDir)
	if err != nil || len(files) != 0 {
		t.Fatalf("stale private staging files: %v, %v", files, err)
	}
}
