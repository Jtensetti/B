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

const replaceHiveLibraryUsage = "bvm replace-hive-library --expect-sha256 HEX OLD.hive --library ALIAS=NEW.comb -o NEW.hive"

func replaceHiveLibrary(args []string) error {
	if len(args) != 7 || args[0] != "--expect-sha256" ||
		!bundlePath(args[2]) || args[3] != "--library" || args[5] != "-o" || !bundlePath(args[6]) {
		return errors.New(replaceHiveLibraryUsage)
	}
	digest := strings.ToLower(args[1])
	alias, library, ok := strings.Cut(args[4], "=")
	if !validHash(digest) || !ok || !ident(alias) || (filepath.Ext(library) != ".comb" && filepath.Ext(library) != ".bir") {
		return errors.New(replaceHiveLibraryUsage)
	}
	output := args[6]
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
	if p == nil || usesNativeProvider(p) {
		return errors.New("library replacement requires a compact pure Bee Hive")
	}
	if p.Modules[alias] == nil {
		return fmt.Errorf("no embedded library %s", alias)
	}
	if err := coveredHiveLibrary(p, alias); err != nil {
		return err
	}

	info, err := os.Stat(library)
	if err != nil || !info.Mode().IsRegular() {
		return fmt.Errorf("expected a regular Comb library at %s", library)
	}
	candidate, err := os.Open(library)
	if err != nil {
		return err
	}
	defer candidate.Close()
	raw, err := io.ReadAll(io.LimitReader(candidate, maxCompactBIR+1))
	if err != nil {
		return err
	}
	if len(raw) > maxCompactBIR {
		return errors.New("candidate Comb exceeds the compact Hive limit")
	}
	next := loadProgram(raw)
	if usesNativeProvider(next) {
		return errors.New("candidate Comb requires a native library host")
	}
	p.Modules[alias] = next
	checkLinks(p)
	for _, cases := range p.ConsumerExamples {
		checkProviderCases(cases, p.Modules)
	}
	raw, err = json.Marshal(p)
	if err != nil {
		return err
	}
	raw = append(raw, '\n')
	if len(raw) > maxCompactBIR {
		return errors.New("replacement exceeds the compact Hive limit")
	}
	archive, err := encodeCompact(raw)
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
