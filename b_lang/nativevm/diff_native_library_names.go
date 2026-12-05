package main

import (
	"debug/elf"
	"fmt"
	"io"
	"os"
	"slices"
	"strings"
	"unicode/utf8"
)

type hiveLibraryChange struct {
	Name   string   `json:"soname"`
	Before []string `json:"before_sha256"`
	After  []string `json:"after_sha256"`
}

// Read a label from already verified bytes without loading a library.
// The label is descriptive; the file hash remains the identity.
func verifiedHiveLibraryNames(b *bundle) (map[string][]string, error) {
	out := map[string][]string{}
	var total int64
	for _, row := range b.manifest.Targets[0].Files {
		if !strings.HasPrefix(row.Path, "native-libraries/") {
			continue
		}
		if row.Path != "native-libraries/"+row.SHA256+".so" || row.Size <= 0 ||
			row.Size > 128<<20 || total+row.Size > 256<<20 {
			return nil, fmt.Errorf("unsupported native library entry %q", row.Path)
		}
		total += row.Size
		name, err := readVerifiedELFName(b, row)
		if err != nil {
			return nil, fmt.Errorf("%s: %w", row.Path, err)
		}
		if name != "" {
			out[name] = append(out[name], row.SHA256)
		}
	}
	return out, nil
}

func readVerifiedELFName(b *bundle, row bundleFile) (string, error) {
	scratch, err := os.CreateTemp("", ".bee-elf-metadata-*")
	if err != nil {
		return "", err
	}
	defer os.Remove(scratch.Name())
	defer scratch.Close()
	if err := b.writeBlob(struct{ io.Writer }{scratch}, row); err != nil {
		return "", err
	}
	f, err := elf.NewFile(io.NewSectionReader(scratch, 0, row.Size))
	if err != nil {
		return "", err
	}
	defer f.Close()
	if f.Type != elf.ET_DYN {
		return "", fmt.Errorf("expected a shared library")
	}
	names, err := f.DynString(elf.DT_SONAME)
	if err != nil || len(names) == 0 {
		return "", err
	}
	if len(names) != 1 || len(names[0]) > 255 || !utf8.ValidString(names[0]) ||
		!localBundlePath(names[0]) || strings.ContainsAny(names[0], "/\\") {
		return "", fmt.Errorf("invalid shared-library name")
	}
	return names[0], nil
}

func compareHiveLibraryNames(before, after map[string][]string) []hiveLibraryChange {
	names := map[string]bool{}
	for name := range before {
		names[name] = true
	}
	for name := range after {
		names[name] = true
	}
	var out []hiveLibraryChange
	for _, name := range sortedModuleNames(names) {
		old := append([]string{}, before[name]...)
		next := append([]string{}, after[name]...)
		slices.Sort(old)
		slices.Sort(next)
		old, next = slices.Compact(old), slices.Compact(next)
		if !slices.Equal(old, next) {
			out = append(out, hiveLibraryChange{name, old, next})
		}
	}
	return out
}
