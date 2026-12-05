package main

import (
	"archive/zip"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"path/filepath"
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
	if err := src.verifyPayloads(payloads); err != nil {
		return err
	}
	manifest := src.manifest
	manifest.Targets = []bundleTarget{*target}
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
