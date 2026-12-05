package main

import (
	"bytes"
	"crypto/sha256"
	"debug/elf"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"runtime"
	"slices"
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

func TestSliceRestoresNativeSnapshotForEachArchitecture(t *testing.T) {
	amd := testRecoveredHiveTarget(t, "amd64 native program", "amd64", elf.EM_X86_64)
	arm := testRecoveredHiveTarget(t, "arm64 native program", "arm64", elf.EM_AARCH64)
	dir := t.TempDir()
	path := filepath.Join(dir, "universal.hive")
	if err := combineBundles(path, []string{amd, arm}); err != nil {
		t.Fatal(err)
	}
	data, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	digest := fmt.Sprintf("%x", sha256.Sum256(data))
	for _, arch := range []string{"amd64", "arm64"} {
		t.Run(arch, func(t *testing.T) {
			pick := filepath.Join(dir, arch+".hive")
			if err := sliceHive([]string{"--target", "linux/" + arch, "--expect-sha256", digest, path, "-o", pick}); err != nil {
				t.Fatal(err)
			}
			archive, err := openBundle(pick)
			if err != nil {
				t.Fatal(err)
			}
			defer archive.release()
			requirements := []string{"A compatible linux/" + arch + " system ABI"}
			if !slices.Equal(archive.manifest.ExternalRequirements, requirements) {
				t.Fatalf("slice requirements %v", archive.manifest.ExternalRequirements)
			}
			out, err := os.CreateTemp(dir, "recovered-*")
			if err != nil {
				t.Fatal(err)
			}
			defer out.Close()
			if err := verifiedSnapshotExecutable(archive, out); err != nil {
				t.Fatal(err)
			}
			data, err := os.ReadFile(out.Name())
			if err != nil {
				t.Fatal(err)
			}
			if got := fmt.Sprintf("%x", sha256.Sum256(data)); got != archive.manifest.Targets[0].Files[0].SHA256 {
				t.Fatalf("changed native program %s", got)
			}
		})
	}

	t.Run("keeps other requirements", func(t *testing.T) {
		armWithExtra := testRecoveredHiveTarget(t, "arm64 with an additional dependency", "arm64", elf.EM_AARCH64, "External data adapter")
		input := filepath.Join(dir, "universal-extra.hive")
		if err := combineBundles(input, []string{amd, armWithExtra}); err != nil {
			t.Fatal(err)
		}
		raw, err := os.ReadFile(input)
		if err != nil {
			t.Fatal(err)
		}
		receipt := fmt.Sprintf("%x", sha256.Sum256(raw))
		output := filepath.Join(dir, "extra-selected.hive")
		if err := sliceHive([]string{"--target", "linux/arm64", "--expect-sha256", receipt, input, "-o", output}); err != nil {
			t.Fatal(err)
		}
		archive, err := openBundle(output)
		if err != nil {
			t.Fatal(err)
		}
		defer archive.release()
		want := []string{"A compatible linux/amd64 system ABI", "A compatible linux/arm64 system ABI", "External data adapter"}
		if !slices.Equal(archive.manifest.ExternalRequirements, want) {
			t.Fatalf("changed ambiguous requirements: %v", archive.manifest.ExternalRequirements)
		}
	})
}
