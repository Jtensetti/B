package main

import (
	"bytes"
	"crypto/sha256"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"runtime"
	"strings"
	"testing"
)

func TestSliceHiveChecksReceiptAndKeepsOnlySelectedPayloads(t *testing.T) {
	local, _ := newTestBundle(t, "native application", runtime.GOOS)
	foreignOS := "linux"
	if runtime.GOOS == "linux" {
		foreignOS = "darwin"
	}
	foreign, _ := newTestBundle(t, "other platform", foreignOS)
	dir := t.TempDir()
	cache := filepath.Join(dir, "cache")
	t.Setenv("BPACK_CACHE", cache)
	input := filepath.Join(dir, "combined.hive")
	output := filepath.Join(dir, "selected.hive")
	if err := combineBundles(input, []string{foreign.zip.Name(), local.zip.Name()}); err != nil {
		t.Fatal(err)
	}
	before, err := os.ReadFile(input)
	if err != nil {
		t.Fatal(err)
	}
	receipt := fmt.Sprintf("%x", sha256.Sum256(before))
	platform := runtime.GOOS + "/" + runtime.GOARCH
	args := []string{"--target", platform, "--expect-sha256", receipt, input, "-o", output}
	other := append([]string(nil), args...)
	other[3] = strings.Repeat("0", 64)
	if err := sliceHive(other); err == nil || !strings.Contains(err.Error(), "SHA-256 mismatch") {
		t.Fatalf("wrong receipt not rejected: %v", err)
	}
	other = append([]string(nil), args...)
	other[1] = "plan9/386"
	if err := sliceHive(other); err == nil || !strings.Contains(err.Error(), "no exact target") {
		t.Fatalf("missing platform not rejected: %v", err)
	}
	if _, err := os.Stat(output); !os.IsNotExist(err) {
		t.Fatalf("output was published prematurely: %v", err)
	}
	if err := sliceHive(args); err != nil {
		t.Fatal(err)
	}
	got, err := os.ReadFile(output)
	if err != nil {
		t.Fatal(err)
	}
	repeat := append([]string(nil), args...)
	repeat[6] = filepath.Join(dir, "repeat.hive")
	if err := sliceHive(repeat); err != nil {
		t.Fatal(err)
	}
	again, err := os.ReadFile(repeat[6])
	if err != nil || !bytes.Equal(got, again) {
		t.Fatalf("repeat output differs: %v", err)
	}
	if err := sliceHive(args); err == nil || !strings.Contains(err.Error(), "already exists") {
		t.Fatalf("existing output not protected: %v", err)
	}
	after, err := os.ReadFile(input)
	if err != nil || !bytes.Equal(before, after) {
		t.Fatalf("source archive changed: %v", err)
	}
	manifest, count, err := inspectHiveManifest(output, true, false, "")
	if err != nil || count != 1 || len(manifest.Targets) != 1 ||
		manifest.Targets[0].OS != runtime.GOOS || manifest.Targets[0].Arch != runtime.GOARCH {
		t.Fatalf("unexpected selected output: %v, %d, %v", manifest, count, err)
	}
	source, err := openBundle(input)
	if err != nil {
		t.Fatal(err)
	}
	defer source.release()
	narrow, err := openBundle(output)
	if err != nil {
		t.Fatal(err)
	}
	defer narrow.release()
	digest := manifest.Targets[0].Files[0].SHA256
	originalRaw, err := source.members["blobs/"+digest].OpenRaw()
	if err != nil {
		t.Fatal(err)
	}
	slicedRaw, err := narrow.members["blobs/"+digest].OpenRaw()
	if err != nil {
		t.Fatal(err)
	}
	x, err := io.ReadAll(originalRaw)
	if err != nil {
		t.Fatal(err)
	}
	y, err := io.ReadAll(slicedRaw)
	if err != nil || !bytes.Equal(x, y) {
		t.Fatalf("compressed payload changed: %v", err)
	}
	if _, err := os.Stat(cache); !os.IsNotExist(err) {
		t.Fatalf("created a runtime cache: %v", err)
	}
}
