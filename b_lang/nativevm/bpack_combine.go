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
	"sort"
	"strings"
)

const combineUsage = "bvm combine -o universal.hive first.hive second.hive ... (or put --expect-sha256 HEX before each input)"

type combineInput struct {
	path, digest string
}

func combineBundles(output string, inputs []string) error {
	if len(inputs) < 2 || !bundlePath(output) {
		return errors.New(combineUsage)
	}
	pinned := inputs[0] == "--expect-sha256"
	var parts []combineInput
	if pinned {
		if len(inputs) < 6 || len(inputs)%3 != 0 {
			return errors.New(combineUsage)
		}
		for i := 0; i < len(inputs); i += 3 {
			digest := strings.ToLower(inputs[i+1])
			if inputs[i] != "--expect-sha256" || !validHash(digest) || !bundlePath(inputs[i+2]) {
				return errors.New(combineUsage)
			}
			parts = append(parts, combineInput{path: inputs[i+2], digest: digest})
		}
		if _, err := os.Lstat(output); !os.IsNotExist(err) {
			if err != nil {
				return err
			}
			return errors.New("pinned combine output must be a new path")
		}
	} else {
		for _, path := range inputs {
			if path == "--expect-sha256" {
				return errors.New(combineUsage)
			}
			parts = append(parts, combineInput{path: path})
		}
	}
	return writeCombinedBundle(output, parts, pinned)
}

func openCombineInput(input combineInput) (*bundle, func(), error) {
	if input.digest == "" {
		part, err := openBundle(input.path)
		if err != nil {
			return nil, nil, err
		}
		return part, func() { part.zip.Close() }, nil
	}
	staged, err := stagePinnedHive(input.path, input.digest)
	if err != nil {
		return nil, nil, err
	}
	done := func() {
		staged.Close()
		os.Remove(staged.Name())
	}
	part, err := openBundleFile(staged)
	if err != nil {
		done()
		return nil, nil, err
	}
	return part, done, nil
}

// Retain the compressed, indexed bytes that the platform builder produced.
// Only the shared manifest and ZIP framing are new.
func writeCombinedBundle(output string, inputs []combineInput, pinned bool) error {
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
		protectInput(input.path, output)
		part, done, err := openCombineInput(input)
		if err != nil {
			return fmt.Errorf("%s: %w", input.path, err)
		}
		err = func() error {
			defer done()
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
				var payloads []bundleFile
				for _, file := range target.Files {
					if !written[file.SHA256] {
						payloads = append(payloads, file)
						written[file.SHA256] = true
					}
				}
				if pinned {
					// The receipt-pinned private copy cannot change between
					// parallel verification and retaining the original order.
					if err := part.verifyPayloads(slices.Clone(payloads)); err != nil {
						return err
					}
				}
				for _, file := range payloads {
					if !pinned {
						if err := part.writeBlob(io.Discard, file); err != nil {
							return err
						}
					}
					if err := archive.Copy(part.members["blobs/"+file.SHA256]); err != nil {
						return err
					}
					if offsets := part.manifest.DeflateRestarts[file.SHA256]; len(offsets) != 0 {
						manifest.DeflateRestarts[file.SHA256] = offsets
					}
				}
			}
			return nil
		}()
		if err != nil {
			return fmt.Errorf("%s: %w", input.path, err)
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
	if pinned {
		return os.Link(tmp.Name(), output)
	}
	return os.Rename(tmp.Name(), output)
}
