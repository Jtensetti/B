package main

import (
	"archive/zip"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"slices"
	"strings"
)

const sliceHiveUsage = "bvm slice-hive --target OS/ARCH --expect-sha256 HEX INPUT.hive -o NEW.hive"

func sliceHive(args []string) error {
	if len(args) != 7 || args[0] != "--target" || args[2] != "--expect-sha256" ||
		args[5] != "-o" || !bundlePath(args[4]) || !bundlePath(args[6]) {
		return fmt.Errorf("E_USAGE: %s", sliceHiveUsage)
	}
	host, arch, ok := strings.Cut(args[1], "/")
	digest := strings.ToLower(args[3])
	if !ok || host == "" || arch == "" || strings.Contains(arch, "/") ||
		host == "any" || arch == "any" || !validHash(digest) {
		return fmt.Errorf("E_USAGE: %s", sliceHiveUsage)
	}
	name, output := args[4], args[6]
	if _, err := os.Lstat(output); !os.IsNotExist(err) {
		if err != nil {
			return err
		}
		return errors.New("slice output already exists")
	}
	staged, err := stagePinnedHive(name, digest)
	if err != nil {
		return err
	}
	defer os.Remove(staged.Name())
	defer staged.Close()
	src, err := openBundleFile(staged)
	if err != nil {
		return err
	}
	if len(src.manifest.Targets) < 2 {
		return errors.New("slice requires a Hive with multiple targets")
	}
	var target *bundleTarget
	for i := range src.manifest.Targets {
		entry := &src.manifest.Targets[i]
		if entry.OS == host && entry.Arch == arch {
			if target != nil {
				return fmt.Errorf("duplicate target %s/%s", host, arch)
			}
			target = entry
		}
	}
	if target == nil {
		return fmt.Errorf("no exact target %s/%s in Hive", host, arch)
	}
	if _, err := src.validateFiles(target); err != nil {
		return err
	}
	seen := map[string]bool{}
	payloads := []bundleFile{}
	for _, file := range target.Files {
		if !seen[file.SHA256] {
			payloads = append(payloads, file)
			seen[file.SHA256] = true
		}
	}
	requirements, snapshotPayloadVerified, err := sliceNativeRequirements(src, target, filepath.Dir(output))
	if err != nil {
		return err
	}
	if !snapshotPayloadVerified {
		if err := src.verifyPayloads(payloads); err != nil {
			return err
		}
	}
	manifest := src.manifest
	manifest.Targets = []bundleTarget{*target}
	manifest.ExternalRequirements = requirements
	manifest.DeflateRestarts = map[string][]int64{}
	for _, file := range payloads {
		if offsets := src.manifest.DeflateRestarts[file.SHA256]; len(offsets) != 0 {
			manifest.DeflateRestarts[file.SHA256] = offsets
		}
	}
	raw, err := json.Marshal(manifest)
	if err != nil || len(raw) > 16<<20 {
		return errors.New("sliced manifest exceeds the bpack v1 limit")
	}
	tmp, err := os.CreateTemp(filepath.Dir(output), ".bee-slice-*")
	if err != nil {
		return err
	}
	defer os.Remove(tmp.Name())
	defer tmp.Close()
	dst := zip.NewWriter(tmp)
	// Preserve member encoding and deterministic ordering for the selected target.
	for _, file := range target.Files {
		if !seen[file.SHA256] {
			continue
		}
		if err := dst.Copy(src.members["blobs/"+file.SHA256]); err != nil {
			return err
		}
		delete(seen, file.SHA256)
	}
	member, err := dst.Create("bpack.json")
	if err != nil {
		return err
	}
	if _, err := member.Write(raw); err != nil {
		return err
	}
	if err := dst.Close(); err != nil {
		return err
	}
	if err := tmp.Close(); err != nil {
		return err
	}
	// The output must be new, including if another process created it
	// while we were reading. Never replace the multi-target archive.
	return os.Link(tmp.Name(), output)
}

// Never discard a non-platform requirement, or guess from a partial set.
func exactSnapshotABISet(src *bundle) bool {
	requirements := src.manifest.ExternalRequirements
	if len(src.manifest.Targets) < 2 || len(requirements) != len(src.manifest.Targets) {
		return false
	}
	known := map[string]bool{}
	for i := range src.manifest.Targets {
		t := &src.manifest.Targets[i]
		if !exactSnapshotPlatform(t.OS, t.Arch) || t.Entry != snapshotEntry(t.OS) ||
			len(t.Args) != 0 || len(t.Files) != 1 || t.Files[0].Path != t.Entry || !t.Files[0].Executable {
			return false
		}
		abi := snapshotABI(t.OS, t.Arch)
		if known[abi] || !slices.Contains(requirements, abi) {
			return false
		}
		known[abi] = true
	}
	return true
}

// A combined archive unions global requirements. When every target declares
// only its system ABI, keep only the chosen ABI after verifying the payload.
func sliceNativeRequirements(src *bundle, target *bundleTarget, dir string) ([]string, bool, error) {
	requirements := src.manifest.ExternalRequirements
	if !exactSnapshotABISet(src) {
		return requirements, false, nil
	}
	ownABI := snapshotABI(target.OS, target.Arch)
	file, err := os.CreateTemp(dir, ".bee-slice-native-*")
	if err != nil {
		return nil, false, err
	}
	defer os.Remove(file.Name())
	defer file.Close()
	if err := src.writeBlob(struct{ io.Writer }{file}, target.Files[0]); err != nil {
		return nil, false, err
	}
	original, err := verifiedArchivedExecutable(file)
	if err != nil || original.Edition != src.manifest.Edition ||
		original.Targets[0].OS != target.OS || original.Targets[0].Arch != target.Arch || !slices.Equal(original.ExternalRequirements, []string{ownABI}) {
		return requirements, true, nil
	}
	return []string{ownABI}, true, nil
}
