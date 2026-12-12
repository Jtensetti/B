package main

import (
	"crypto/sha256"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"strings"
)

const replaceHiveLibraryUsage = "bvm replace-hive-library [--print-sha256] --expect-sha256 HEX OLD.hive --library ALIAS=NEW.comb [--library ...] [--expect-library-sha256 ALIAS=HEX ...] [--verify-stdio HEX=CASES.json] -o NEW.hive"

func replaceHiveLibrary(args []string, receipt io.Writer) error {
	printReceipt := len(args) > 0 && args[0] == "--print-sha256"
	if printReceipt {
		args = args[1:]
	}
	if len(args) < 7 || len(args)%2 == 0 || args[0] != "--expect-sha256" ||
		!bundlePath(args[2]) || args[len(args)-2] != "-o" || !bundlePath(args[len(args)-1]) {
		return errors.New(replaceHiveLibraryUsage)
	}
	digest := strings.ToLower(args[1])
	if !validHash(digest) {
		return errors.New(replaceHiveLibraryUsage)
	}
	replacements := map[string]string{}
	receipts := map[string]string{}
	var casesPath, casesSHA string
	for i := 3; i < len(args)-2; i += 2 {
		alias, value, ok := strings.Cut(args[i+1], "=")
		if !ok || (args[i] != "--verify-stdio" && !ident(alias)) {
			return errors.New(replaceHiveLibraryUsage)
		}
		switch args[i] {
		case "--verify-stdio":
			if casesPath != "" || !validHash(strings.ToLower(alias)) || value == "" {
				return errors.New(replaceHiveLibraryUsage)
			}
			casesPath, casesSHA = value, strings.ToLower(alias)
		case "--library":
			if filepath.Ext(value) != ".comb" && filepath.Ext(value) != ".bir" {
				return errors.New(replaceHiveLibraryUsage)
			}
			if _, repeated := replacements[alias]; repeated {
				return fmt.Errorf("duplicate replacement for %s", alias)
			}
			replacements[alias] = value
		case "--expect-library-sha256":
			value = strings.ToLower(value)
			if !validHash(value) {
				return errors.New(replaceHiveLibraryUsage)
			}
			if _, repeated := receipts[alias]; repeated {
				return fmt.Errorf("duplicate library receipt for %s", alias)
			}
			receipts[alias] = value
		default:
			return errors.New(replaceHiveLibraryUsage)
		}
	}
	if len(replacements) == 0 {
		return errors.New(replaceHiveLibraryUsage)
	}
	if len(receipts) != 0 {
		for _, alias := range sortedModuleNames(receipts) {
			if _, replaced := replacements[alias]; !replaced {
				return fmt.Errorf("library receipt without replacement for %s", alias)
			}
		}
		for _, alias := range sortedModuleNames(replacements) {
			if _, pinned := receipts[alias]; !pinned {
				return fmt.Errorf("missing library receipt for %s", alias)
			}
		}
	}
	var cases []replacementCase
	if casesPath != "" {
		if len(receipts) == 0 {
			return errors.New("whole-program cases require receipts for all replacement libraries")
		}
		var err error
		cases, err = readReplacementCases(casesPath, casesSHA)
		if err != nil {
			return err
		}
	}
	output := args[len(args)-1]
	if _, err := os.Lstat(output); !os.IsNotExist(err) {
		return errors.New("replacement output must be a new path")
	}
	staged, err := stagePinnedHive(args[2], digest)
	if err != nil {
		return err
	}
	defer os.Remove(staged.Name())
	defer staged.Close()
	p, _, err := checkedCompactFile(staged)
	if err != nil {
		return err
	}
	var manifest *bundleManifest
	if p == nil {
		p, manifest, err = readZipReplacementHive(staged)
		if err != nil {
			return err
		}
	}
	if usesNativeProvider(p) {
		return errors.New(replacePortableOnly)
	}
	aliases := sortedModuleNames(replacements)
	for _, alias := range aliases {
		if p.Modules[alias] == nil {
			return fmt.Errorf("no embedded library %s", alias)
		}
		if err := coveredHiveLibrary(p, alias); err != nil {
			return err
		}
	}
	for _, alias := range aliases {
		next, err := readHiveReplacementLibrary(replacements[alias], receipts[alias])
		if err != nil {
			return fmt.Errorf("%s: %w", alias, err)
		}
		p.Modules[alias] = next
	}
	checkLinks(p, true)
	for _, cases := range p.ConsumerExamples {
		checkProviderCases(cases, p.Modules)
	}
	raw, err := json.Marshal(p)
	if err != nil {
		return err
	}
	raw = append(raw, '\n')
	if len(raw) > maxCompactBIR {
		return errors.New("replacement exceeds the portable Comb limit")
	}
	var archive []byte
	if manifest == nil {
		archive, err = encodeCompact(raw)
	} else {
		archive, err = encodeZipReplacementHive(raw, *manifest)
	}
	if err != nil {
		return err
	}
	tmp, err := os.CreateTemp(filepath.Dir(output), ".bee-replace-library-*.hive")
	if err != nil {
		return err
	}
	defer os.Remove(tmp.Name())
	defer tmp.Close()
	if _, err := tmp.Write(archive); err != nil {
		return err
	}
	if err := tmp.Close(); err != nil {
		return err
	}
	var archiveSHA string
	if printReceipt || len(cases) != 0 {
		archiveSHA = fmt.Sprintf("%x", sha256.Sum256(archive))
	}
	if len(cases) != 0 {
		jobs := []hiveStdioInput{
			{label: "baseline", private: staged, digest: digest},
			{label: "replacement", private: tmp, digest: archiveSHA},
		}
		if err := runHiveStdioCases(jobs, cases); err != nil {
			return fmt.Errorf("whole-program %w", err)
		}
	}
	// Recheck at publication: no output or baseline may be overwritten.
	if err := os.Link(tmp.Name(), output); err != nil {
		return err
	}
	if printReceipt {
		if _, err := fmt.Fprintln(receipt, archiveSHA); err != nil {
			return fmt.Errorf("replacement published but receipt could not be written: %w", err)
		}
	}
	return nil
}

func readHiveReplacementLibrary(library, digest string) (*program, error) {
	info, err := os.Stat(library)
	if err != nil || !info.Mode().IsRegular() {
		return nil, fmt.Errorf("expected a regular Comb library at %s", library)
	}
	candidate, err := os.Open(library)
	if err != nil {
		return nil, err
	}
	defer candidate.Close()
	raw, err := io.ReadAll(io.LimitReader(candidate, maxCompactBIR+1))
	if err != nil {
		return nil, err
	}
	if len(raw) > maxCompactBIR {
		return nil, errors.New("candidate Comb exceeds the compact Hive limit")
	}
	// Check the bytes we will actually parse, not a separate read of the path.
	if digest != "" && fmt.Sprintf("%x", sha256.Sum256(raw)) != digest {
		return nil, errors.New("replacement Comb SHA-256 mismatch")
	}
	next := loadProgram(raw)
	if usesNativeProvider(next) {
		return nil, errors.New("candidate Comb requires a native library host")
	}
	return next, nil
}

func coveredHiveLibrary(p *program, alias string) error {
	covered := map[string]bool{}
	for _, raw := range p.ConsumerExamples {
		var rows map[string][]json.RawMessage
		if err := json.Unmarshal(raw, &rows); err != nil {
			return errors.New("invalid sealed examples")
		}
		for name, cases := range rows {
			if len(cases) != 0 {
				covered[name] = true
			}
		}
	}
	found := false
	for _, name := range sortedModuleNames(p.Links) {
		if target := p.Links[name]; strings.HasPrefix(target, alias+".") {
			found = true
			if !covered[target] {
				return fmt.Errorf("no sealed examples for %s", target)
			}
		}
	}
	if !found {
		return errors.New("no linked operations use this library")
	}
	return nil
}
