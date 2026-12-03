package main

import (
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
)

func inspectBundle(name string, verify bool, allowedRequirements map[string]bool) error {
	_, manifest, err := readCompact(name)
	if err != nil {
		return err
	}
	if manifest != nil {
		return printInspection(name, verify, 1, manifest, allowedRequirements)
	}
	b, err := openBundle(name)
	if err != nil {
		return err
	}
	defer b.zip.Close()
	if len(b.manifest.Targets) == 0 {
		return errors.New("bpack has no targets")
	}
	seen := map[string]bool{}
	for i := range b.manifest.Targets {
		files, err := b.validateFiles(&b.manifest.Targets[i])
		if err != nil {
			return err
		}
		if verify {
			for _, file := range files {
				if !seen[file.SHA256] {
					if err := b.writeBlob(io.Discard, file); err != nil {
						return err
					}
					seen[file.SHA256] = true
				}
			}
		}
	}
	return printInspection(name, verify, len(seen), &b.manifest, allowedRequirements)
}

func printInspection(name string, verify bool, count int, manifest *bundleManifest, allowedRequirements map[string]bool) error {
	if allowedRequirements != nil {
		var unexpected []string
		for _, requirement := range manifest.ExternalRequirements {
			if !allowedRequirements[requirement] {
				unexpected = append(unexpected, requirement)
			}
		}
		if len(unexpected) != 0 {
			return fmt.Errorf("Hive declares external requirements not allowed by this check: %q", unexpected)
		}
	}
	if verify {
		fmt.Printf("Verified %d distinct payloads in %s\n", count, name)
		return nil
	}
	encoder := json.NewEncoder(os.Stdout)
	encoder.SetIndent("", "  ")
	return encoder.Encode(manifest)
}
