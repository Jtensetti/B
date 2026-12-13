package main

import (
	"bytes"
	"crypto/sha256"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"strings"
)

const verifyHiveUsage = "bvm inspect [--standalone] [--expect-sha256 HEX] FILE | bvm verify [--standalone | --embedded-native [--target OS/ARCH]] [--expect-sha256 HEX] [--no-declared-externals | --allow-requirement REQUIREMENT ...] FILE"
const nativeHiveTrailer = "BEEHV01\n"

func hasNativeHiveTrailer(file *os.File) (bool, error) {
	info, err := file.Stat()
	if err != nil {
		return false, err
	}
	var marker [len(nativeHiveTrailer)]byte
	if info.Size() < int64(len(marker)) {
		return false, nil
	}
	_, err = file.ReadAt(marker[:], info.Size()-int64(len(marker)))
	return err == nil && string(marker[:]) == nativeHiveTrailer, err
}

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

func verifyFileDigest(file *os.File, expectedSHA string) error {
	if expectedSHA == "" {
		return nil
	}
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
	return nil
}

func inspectBundle(name string, verify, standalone bool, allowedRequirements map[string]bool, expectedSHA string) error {
	manifest, count, err := inspectHiveManifest(name, verify, standalone, expectedSHA)
	if err != nil {
		return err
	}
	return printInspection(name, verify, standalone, count, manifest, allowedRequirements)
}

func inspectHiveManifest(name string, verify, standalone bool, expectedSHA string) (*bundleManifest, int, error) {
	if expectedSHA != "" {
		// The receipt and the inspection must refer to the same bytes,
		// even if a publisher modifies the original open file in place.
		stage, err := stagePinnedHive(name, expectedSHA)
		if err != nil {
			return nil, 0, err
		}
		defer os.Remove(stage.Name())
		defer stage.Close()
		return inspectOpenedHive(stage, verify, standalone)
	}
	file, err := os.Open(name)
	if err != nil {
		return nil, 0, err
	}
	defer file.Close()
	return inspectOpenedHive(file, verify, standalone)
}

func inspectOpenedHive(file *os.File, verify, standalone bool) (*bundleManifest, int, error) {
	return inspectHivePrograms(file, verify, standalone, false)
}

// Only a candidate for publication must meet today's library policy. Preserve
// the original inspection and launch behavior for existing deliveries.
func inspectHivePrograms(file *os.File, verify, standalone, publishing bool) (*bundleManifest, int, error) {
	if standalone {
		native, err := hasNativeHiveTrailer(file)
		if err != nil {
			return nil, 0, err
		}
		if !native {
			raw, ok := readEmbedded(file, maxCompactBIR)
			if !ok {
				if _, _, tool := readToolPayload(file); tool {
					m, err := verifiedArchivedExecutable(file)
					return m, 1, err
				}
				return nil, 0, errors.New("not a supported standalone Bee executable")
			}
			return compactManifest(raw, loadProgram(raw)), 1, nil
		}
	} else {
		p, raw, err := checkedCompactFile(file)
		if err != nil {
			return nil, 0, err
		}
		if p != nil {
			if publishing {
				checkLinks(p, true)
			}
			return compactManifest(raw, p), 1, nil
		}
	}
	b, err := openBundleFile(file)
	if err != nil {
		return nil, 0, err
	}
	if len(b.manifest.Targets) == 0 {
		return nil, 0, errors.New("bpack has no targets")
	}
	seen := map[string]bool{}
	var payloads []bundleFile
	for i := range b.manifest.Targets {
		target := &b.manifest.Targets[i]
		files, err := b.validateFiles(target)
		if err != nil {
			return nil, 0, err
		}
		if publishing && target.Entry == "@bir" && len(b.manifest.Targets) == 1 {
			entry := files[target.Args[0]]
			var buf bytes.Buffer
			if err := b.writeBlob(&buf, entry); err != nil {
				return nil, 0, err
			}
			p := loadProgram(buf.Bytes())
			if p.Edition != "" && p.Edition != b.manifest.Edition {
				return nil, 0, errors.New("Comb language edition does not match the Hive")
			}
			checkLinks(p, true)
			seen[entry.SHA256] = true // writeBlob already verified this payload
		}
		if verify {
			for _, file := range target.Files {
				if !seen[file.SHA256] {
					payloads = append(payloads, file)
					seen[file.SHA256] = true
				}
			}
		}
	}
	if err := b.verifyPayloads(payloads); err != nil {
		return nil, 0, err
	}
	return &b.manifest, len(seen), nil
}

func printInspection(name string, verify, standalone bool, count int, manifest *bundleManifest, allowedRequirements map[string]bool) error {
	if err := checkExternalRequirements(manifest.ExternalRequirements, allowedRequirements); err != nil {
		return err
	}
	if verify {
		fmt.Printf("Verified %d distinct payloads in %s\n", count, name)
		return nil
	}
	encoder := json.NewEncoder(os.Stdout)
	encoder.SetIndent("", "  ")
	if standalone {
		return encoder.Encode(struct {
			*bundleManifest
			EmbeddedPayload bool `json:"embedded_payload"`
		}{manifest, true})
	}
	return encoder.Encode(manifest)
}

func checkExternalRequirements(requirements []string, allowedRequirements map[string]bool) error {
	if allowedRequirements != nil {
		var unexpected []string
		for _, requirement := range requirements {
			if !allowedRequirements[requirement] {
				unexpected = append(unexpected, requirement)
			}
		}
		if len(unexpected) != 0 {
			return fmt.Errorf("Hive declares external requirements not allowed by this check: %q", unexpected)
		}
	}
	return nil
}
