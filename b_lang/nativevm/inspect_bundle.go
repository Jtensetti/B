package main

import (
	"crypto/sha256"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"strings"
)

const verifyHiveUsage = "bvm inspect PROGRAM.hive | bvm verify [--expect-sha256 HEX] [--no-declared-externals | --allow-requirement REQUIREMENT ...] PROGRAM.hive"

func verifyOptions(args []string) (map[string]bool, string, bool) {
	var allowed map[string]bool
	var digest string
	noExternals := false
	for i := 0; i < len(args); i++ {
		switch args[i] {
		case "--expect-sha256":
			if digest != "" || i+1 == len(args) {
				return nil, "", false
			}
			i++
			digest = strings.ToLower(args[i])
			if !validHash(digest) {
				return nil, "", false
			}
		case "--no-declared-externals":
			if allowed != nil {
				return nil, "", false
			}
			allowed = map[string]bool{}
			noExternals = true
		case "--allow-requirement":
			if noExternals || i+1 == len(args) || strings.TrimSpace(args[i+1]) == "" {
				return nil, "", false
			}
			if allowed == nil {
				allowed = map[string]bool{}
			}
			i++
			allowed[args[i]] = true
		default:
			return nil, "", false
		}
	}
	return allowed, digest, true
}

func inspectBundle(name string, verify bool, allowedRequirements map[string]bool, expectedSHA string) error {
	file, err := os.Open(name)
	if err != nil {
		return err
	}
	defer file.Close()
	if expectedSHA != "" {
		st, err := file.Stat()
		if err != nil {
			return err
		}
		if !st.Mode().IsRegular() {
			return errors.New("expected a regular Hive archive")
		}
		hash := sha256.New()
		n, err := io.Copy(hash, io.NewSectionReader(file, 0, st.Size()))
		if err != nil {
			return err
		}
		if n != st.Size() {
			return errors.New("Hive size changed during verification")
		}
		observed := fmt.Sprintf("%x", hash.Sum(nil))
		if observed != expectedSHA {
			return fmt.Errorf("Hive SHA-256 mismatch: expected %s, got %s", expectedSHA, observed)
		}
	}
	// Both representations must inspect the same opened file that was hashed.
	p, raw, err := checkedCompactFile(file)
	if err != nil {
		return err
	}
	if p != nil {
		return printInspection(name, verify, 1, compactManifest(raw, p), allowedRequirements)
	}
	b, err := openBundleFile(file)
	if err != nil {
		return err
	}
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
