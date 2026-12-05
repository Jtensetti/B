package main

import (
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"strings"
)

const replaceHiveLibraryUsage = "bvm replace-hive-library --expect-sha256 HEX OLD.hive --library ALIAS=NEW.comb [--library ...] -o NEW.hive"

func replaceHiveLibrary(args []string) error {
	if len(args) < 7 || len(args)%2 == 0 || args[0] != "--expect-sha256" ||
		!bundlePath(args[2]) || args[len(args)-2] != "-o" || !bundlePath(args[len(args)-1]) {
		return errors.New(replaceHiveLibraryUsage)
	}
	digest := strings.ToLower(args[1])
	if !validHash(digest) {
		return errors.New(replaceHiveLibraryUsage)
	}
	replacements := map[string]string{}
	for i := 3; i < len(args)-2; i += 2 {
		alias, library, ok := strings.Cut(args[i+1], "=")
		if args[i] != "--library" || !ok || !ident(alias) || (filepath.Ext(library) != ".comb" && filepath.Ext(library) != ".bir") {
			return errors.New(replaceHiveLibraryUsage)
		}
		if _, repeated := replacements[alias]; repeated {
			return fmt.Errorf("duplicate replacement for %s", alias)
		}
		replacements[alias] = library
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
		next, err := readHiveReplacementLibrary(replacements[alias])
		if err != nil {
			return fmt.Errorf("%s: %w", alias, err)
		}
		p.Modules[alias] = next
	}
	checkLinks(p)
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
	tmp, err := os.CreateTemp(filepath.Dir(output), ".bee-replace-library-*")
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
	// Recheck at publication: no output or baseline may be overwritten.
	return os.Link(tmp.Name(), output)
}

func readHiveReplacementLibrary(library string) (*program, error) {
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
