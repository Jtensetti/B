package main

import (
	"archive/zip"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"sort"
	"strings"
)

// combineBundles retains the compressed, indexed bytes that the platform
// builder produced. Only the single shared manifest and ZIP framing are new.
func combineBundles(output string, inputs []string) error {
	if len(inputs) < 2 || !strings.EqualFold(filepath.Ext(output), ".bpack") {
		return errors.New("usage: bvm combine -o universal.bpack first.bpack second.bpack ...")
	}
	tmp, err := os.CreateTemp(filepath.Dir(output), ".b-combine-*")
	if err != nil {
		return err
	}
	defer os.Remove(tmp.Name())
	defer tmp.Close()
	archive := zip.NewWriter(tmp)
	manifest := bundleManifest{Format: "bpack", Version: 1, DeflateRestarts: map[string][]int64{}}
	written := map[string]bool{}
	selected := map[[2]string]bool{}
	required := map[string]bool{}
	// A portable compact BIR is already universal. This operation combines
	// target-specific ZIP deliveries chosen by the owner.
	for _, input := range inputs {
		protectInput(input, output)
		part, err := openBundle(input)
		if err != nil {
			return fmt.Errorf("%s: %w", input, err)
		}
		err = func() error {
			defer part.zip.Close()
			if len(part.manifest.Targets) == 0 {
				return errors.New("empty target list")
			}
			if manifest.Edition == "" {
				manifest.Edition = part.manifest.Edition
			} else if manifest.Edition != part.manifest.Edition {
				return errors.New("cannot combine different source editions")
			}
			for _, requirement := range part.manifest.ExternalRequirements {
				required[requirement] = true
			}
			for _, target := range part.manifest.Targets {
				key := [2]string{target.OS, target.Arch}
				if selected[key] {
					return fmt.Errorf("duplicate target %s/%s", key[0], key[1])
				}
				if _, err := part.validateFiles(&target); err != nil {
					return err
				}
				selected[key] = true
				manifest.Targets = append(manifest.Targets, target)
				for _, file := range target.Files {
					if written[file.SHA256] {
						continue
					}
					if err := part.writeBlob(io.Discard, file); err != nil {
						return err
					}
					if err := archive.Copy(part.members["blobs/"+file.SHA256]); err != nil {
						return err
					}
					written[file.SHA256] = true
					if offsets := part.manifest.DeflateRestarts[file.SHA256]; len(offsets) != 0 {
						manifest.DeflateRestarts[file.SHA256] = offsets
					}
				}
			}
			return nil
		}()
		if err != nil {
			return fmt.Errorf("%s: %w", input, err)
		}
	}
	for requirement := range required {
		manifest.ExternalRequirements = append(manifest.ExternalRequirements, requirement)
	}
	sort.Strings(manifest.ExternalRequirements)
	raw, err := json.Marshal(manifest)
	if err != nil || len(raw) > 16<<20 {
		return errors.New("combined manifest exceeds the bpack v1 limit")
	}
	member, err := archive.Create("bpack.json")
	if err != nil {
		return err
	}
	if _, err = member.Write(raw); err != nil {
		return err
	}
	if err = archive.Close(); err != nil {
		return err
	}
	if err = tmp.Close(); err != nil {
		return err
	}
	return os.Rename(tmp.Name(), output)
}
