package main

import (
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"slices"
	"strings"
)

const diffHiveUsage = "bvm diff-hive [--require-same | --require-same-embedded | --require-same-file FILE ... | --require-same-tree DIR ...] [--embedded-native] [--target OS/ARCH] [--library-names] [--expect-before-sha256 HEX] [--expect-after-sha256 HEX] BEFORE.hive AFTER.hive"

var errHiveDifference = errors.New("Hive deliveries differ")

type hiveChange[T any] struct {
	Before T `json:"before"`
	After  T `json:"after"`
}

type hiveFileChange struct {
	Path   string      `json:"path"`
	Before *bundleFile `json:"before,omitempty"`
	After  *bundleFile `json:"after,omitempty"`
}

type hiveStart struct {
	Entry string   `json:"entry"`
	Args  []string `json:"args"`
}

type hiveTargetChange struct {
	OS     string                 `json:"os"`
	Arch   string                 `json:"arch"`
	Status string                 `json:"status"`
	Start  *hiveChange[hiveStart] `json:"start,omitempty"`
	Files  []hiveFileChange       `json:"files,omitempty"`
}

type hiveProtectedFile struct {
	OS     string `json:"os"`
	Arch   string `json:"arch"`
	Path   string `json:"path"`
	Status string `json:"status"`
}

type hiveProtectedTree struct {
	OS          string `json:"os"`
	Arch        string `json:"arch"`
	Path        string `json:"path"`
	Status      string `json:"status"`
	BeforeFiles int    `json:"before_files"`
	AfterFiles  int    `json:"after_files"`
}

type hiveDiff struct {
	ProtectedTrees []hiveProtectedTree   `json:"protected_trees,omitempty"`
	ProtectedFiles []hiveProtectedFile   `json:"protected_files,omitempty"`
	SelectedTarget string                `json:"selected_target,omitempty"`
	Edition        *hiveChange[string]   `json:"edition,omitempty"`
	Requirements   *hiveChange[[]string] `json:"external_requirements,omitempty"`
	Targets        []hiveTargetChange    `json:"targets"`
	Libraries      []hiveLibraryChange   `json:"library_names,omitempty"`
	Embedded       *hiveDiff             `json:"embedded_native,omitempty"`
}

// Compare archive contents and declared requirements, not ZIP encoding or implementation behavior.
func diffHive(before, after string, output io.Writer) error {
	return diffHiveLayers(before, after, false, output)
}

type hiveDiffOptions struct {
	requireSame     bool
	requireEmbedded bool
	requireFiles    []string
	requireTrees    []string
	nested          bool
	libraryNames    bool
	target          string
	beforeDigest    string
	afterDigest     string
}

func (opts *hiveDiffOptions) parse(args []string) (string, string, bool) {
	for len(args) > 2 {
		switch args[0] {
		case "--require-same":
			if opts.requireSame {
				return "", "", false
			}
			opts.requireSame = true
			args = args[1:]
		case "--require-same-embedded":
			if opts.requireEmbedded {
				return "", "", false
			}
			opts.requireEmbedded = true
			args = args[1:]
		case "--require-same-file", "--require-same-tree":
			path := args[1]
			rules := &opts.requireFiles
			if args[0] == "--require-same-tree" {
				rules = &opts.requireTrees
			}
			if len(opts.requireFiles)+len(opts.requireTrees) >= 32 || !localBundlePath(path) || slices.Contains(*rules, path) {
				return "", "", false
			}
			*rules = append(*rules, path)
			args = args[2:]
		case "--embedded-native":
			if opts.nested {
				return "", "", false
			}
			opts.nested = true
			args = args[1:]
		case "--library-names":
			if opts.libraryNames {
				return "", "", false
			}
			opts.libraryNames = true
			args = args[1:]
		case "--target":
			host, arch, ok := strings.Cut(args[1], "/")
			if opts.target != "" || !ok || !exactSnapshotPlatform(host, arch) {
				return "", "", false
			}
			opts.target = args[1]
			args = args[2:]
		case "--expect-before-sha256", "--expect-after-sha256":
			want := &opts.beforeDigest
			if args[0] == "--expect-after-sha256" {
				want = &opts.afterDigest
			}
			digest := strings.ToLower(args[1])
			if *want != "" || !validHash(digest) {
				return "", "", false
			}
			*want = digest
			args = args[2:]
		default:
			return "", "", false
		}
	}
	if len(args) != 2 || !bundlePath(args[0]) || !bundlePath(args[1]) {
		return "", "", false
	}
	if opts.requireEmbedded {
		if opts.requireSame || opts.beforeDigest == "" || opts.afterDigest == "" {
			return "", "", false
		}
		opts.nested = true
	}
	if opts.libraryNames && (!opts.nested || opts.beforeDigest == "" || opts.afterDigest == "") {
		return "", "", false
	}
	if opts.target != "" && (!opts.nested || opts.requireSame || opts.libraryNames ||
		opts.beforeDigest == "" || opts.afterDigest == "") {
		return "", "", false
	}
	if !opts.validFilePolicy() {
		return "", "", false
	}
	return args[0], args[1], true
}

func (opts hiveDiffOptions) validFilePolicy() bool {
	return len(opts.requireFiles) == 0 && len(opts.requireTrees) == 0 || (!opts.nested && !opts.requireSame && !opts.requireEmbedded &&
		opts.target == "" && opts.beforeDigest != "" && opts.afterDigest != "")
}

func diffHiveLayers(before, after string, nested bool, output io.Writer) error {
	return diffHiveWithOptions(before, after, hiveDiffOptions{nested: nested}, output)
}

func diffHiveWithOptions(before, after string, opts hiveDiffOptions, output io.Writer) error {
	if !opts.validFilePolicy() {
		return fmt.Errorf("protected archive paths need both exact receipts and no other comparison policy")
	}
	if opts.target != "" && (!opts.nested || opts.requireSame || opts.libraryNames ||
		opts.beforeDigest == "" || opts.afterDigest == "") {
		return fmt.Errorf("targeted comparison needs embedded mode and both exact receipts")
	}
	read := func(path, digest string) (*bundleManifest, *bundleManifest, map[string][]string, error) {
		var file *os.File
		var err error
		if digest == "" {
			file, err = os.Open(path)
		} else {
			file, err = stagePinnedHive(path, digest)
		}
		if err != nil {
			return nil, nil, nil, err
		}
		if digest != "" {
			defer os.Remove(file.Name())
		}
		defer file.Close()
		if opts.nested {
			return verifiedHiveLayers(file, opts.libraryNames, opts.beforeDigest != "" && opts.afterDigest != "", opts.target)
		}
		manifest, _, err := inspectOpenedHive(file, true, false)
		return manifest, nil, nil, err
	}
	old, oldNested, oldNames, err := read(before, opts.beforeDigest)
	if err != nil {
		return fmt.Errorf("before Hive: %w", err)
	}
	next, newNested, newNames, err := read(after, opts.afterDigest)
	if err != nil {
		return fmt.Errorf("after Hive: %w", err)
	}
	result, err := compareHiveManifestsWithPolicy(old, next, opts.requireFiles, opts.requireTrees)
	if err != nil {
		return err
	}
	result.SelectedTarget = opts.target
	if opts.nested {
		embedded, err := compareHiveManifests(oldNested, newNested)
		if err != nil {
			return err
		}
		if opts.libraryNames {
			embedded.Libraries = compareHiveLibraryNames(oldNames, newNames)
		}
		result.Embedded = &embedded
	}
	e := json.NewEncoder(output)
	e.SetIndent("", "  ")
	if err := e.Encode(result); err != nil {
		return err
	}
	if (opts.requireSame && result.changed()) || slices.ContainsFunc(result.ProtectedFiles, func(f hiveProtectedFile) bool {
		return f.Status != "same"
	}) || slices.ContainsFunc(result.ProtectedTrees, func(t hiveProtectedTree) bool {
		return t.Status != "same"
	}) ||
		(opts.requireEmbedded && (result.Embedded == nil || result.Embedded.changed())) {
		return errHiveDifference
	}
	return nil
}

func (d hiveDiff) changed() bool {
	return d.Edition != nil || d.Requirements != nil || len(d.Targets) != 0 ||
		len(d.Libraries) != 0 || (d.Embedded != nil && d.Embedded.changed())
}

// Read sealed file manifests without running or exporting the original
// executables. Exact multi-target snapshots require receipts on both sides.
func verifiedHiveLayers(source *os.File, includeNames, pinnedPair bool, platform string) (*bundleManifest, *bundleManifest, map[string][]string, error) {
	archive, err := openBundleFile(source)
	if err != nil {
		return nil, nil, nil, err
	}
	temp, err := os.CreateTemp("", ".bee-inspect-native-*")
	if err != nil {
		return nil, nil, nil, err
	}
	defer os.Remove(temp.Name())
	defer temp.Close()
	if platform != "" {
		outer, inner, err := verifiedHiveTargetLayers(archive, temp, platform)
		return outer, inner, nil, err
	}
	if len(archive.manifest.Targets) > 1 {
		if !pinnedPair {
			return nil, nil, nil, fmt.Errorf("multi-target embedded comparison requires both Hive receipts")
		}
		if includeNames {
			return nil, nil, nil, fmt.Errorf("--library-names requires single-target native snapshots")
		}
		embedded := &bundleManifest{
			Edition:              archive.manifest.Edition,
			ExternalRequirements: archive.manifest.ExternalRequirements,
		}
		if err := walkExactMultiTargetSnapshot(archive, temp, func(target bundleTarget) {
			embedded.Targets = append(embedded.Targets, target)
		}); err != nil {
			return nil, nil, nil, err
		}
		return &archive.manifest, embedded, nil, nil
	}
	embedded, err := verifiedSnapshotManifest(archive, temp)
	if err != nil {
		return nil, nil, nil, err
	}
	var names map[string][]string
	if includeNames {
		inner, err := openBundleFile(temp)
		if err != nil {
			return nil, nil, nil, err
		}
		names, err = verifiedHiveLibraryNames(inner)
		if err != nil {
			return nil, nil, nil, err
		}
	}
	return &archive.manifest, embedded, names, nil
}

// Only the selected payload is decoded. The caller has already pinned the
// complete archive bytes, so a scoped result is not a full verification.
func verifiedHiveTargetLayers(archive *bundle, temp *os.File, platform string) (*bundleManifest, *bundleManifest, error) {
	if len(archive.manifest.Targets) == 1 {
		target := archive.manifest.Targets[0]
		if target.OS+"/"+target.Arch != platform {
			return nil, nil, fmt.Errorf("no exact target %s in Hive", platform)
		}
		inner, err := verifiedSnapshotManifest(archive, temp)
		return &archive.manifest, inner, err
	}
	target, err := selectExactSnapshotTarget(archive, platform)
	if err != nil {
		return nil, nil, err
	}
	requirements := []string{snapshotABI(target.OS, target.Arch)}
	inner, err := verifiedSnapshotTarget(archive, temp, target, requirements)
	if err != nil {
		return nil, nil, err
	}
	outer := archive.manifest
	outer.Targets = []bundleTarget{*target}
	outer.ExternalRequirements = requirements
	return &outer, inner, nil
}

func compareHiveManifests(before, after *bundleManifest, protected ...string) (hiveDiff, error) {
	return compareHiveManifestsWithPolicy(before, after, protected, nil)
}

func compareHiveManifestsWithPolicy(before, after *bundleManifest, protected, trees []string) (hiveDiff, error) {
	out := hiveDiff{Targets: []hiveTargetChange{}}
	if before.Edition != after.Edition {
		out.Edition = &hiveChange[string]{before.Edition, after.Edition}
	}
	oldReq, newReq := sortedRequirements(before.ExternalRequirements), sortedRequirements(after.ExternalRequirements)
	if !slices.Equal(oldReq, newReq) {
		out.Requirements = &hiveChange[[]string]{oldReq, newReq}
	}
	type key struct{ os, arch string }
	all := map[key]bool{}
	readTargets := func(items []bundleTarget) (map[key]bundleTarget, error) {
		m := make(map[key]bundleTarget, len(items))
		for _, t := range items {
			k := key{t.OS, t.Arch}
			if _, found := m[k]; found {
				return nil, fmt.Errorf("duplicate Hive target %s/%s", k.os, k.arch)
			}
			m[k], all[k] = t, true
		}
		return m, nil
	}
	old, err := readTargets(before.Targets)
	if err != nil {
		return out, err
	}
	next, err := readTargets(after.Targets)
	if err != nil {
		return out, err
	}
	targets := make([]key, 0, len(all))
	for k := range all {
		targets = append(targets, k)
	}
	slices.SortFunc(targets, func(a, b key) int {
		if a.os != b.os {
			return strings.Compare(a.os, b.os)
		}
		return strings.Compare(a.arch, b.arch)
	})
	protected = slices.Clone(protected)
	slices.Sort(protected)
	trees = slices.Clone(trees)
	slices.Sort(trees)
	for _, k := range targets {
		a, left := old[k]
		b, right := next[k]
		if len(protected) != 0 {
			for _, path := range protected {
				result := hiveProtectedFile{OS: k.os, Arch: k.arch, Path: path, Status: "same"}
				oldFile := slices.IndexFunc(a.Files, func(f bundleFile) bool { return f.Path == path })
				newFile := slices.IndexFunc(b.Files, func(f bundleFile) bool { return f.Path == path })
				switch {
				case oldFile == -1 && newFile == -1:
					result.Status = "missing_both"
				case oldFile == -1:
					result.Status = "missing_before"
				case newFile == -1:
					result.Status = "missing_after"
				case a.Files[oldFile] != b.Files[newFile]:
					result.Status = "changed"
				}
				out.ProtectedFiles = append(out.ProtectedFiles, result)
			}
		}
		t := hiveTargetChange{OS: k.os, Arch: k.arch, Status: "changed", Files: compareHiveFiles(a.Files, b.Files)}
		for _, path := range trees {
			prefix := path + "/"
			count := func(files []bundleFile) int {
				n := 0
				for _, f := range files {
					if strings.HasPrefix(f.Path, prefix) {
						n++
					}
				}
				return n
			}
			left, right := count(a.Files), count(b.Files)
			rule := hiveProtectedTree{k.os, k.arch, path, "same", left, right}
			switch {
			case left == 0 && right == 0:
				rule.Status = "missing_both"
			case left == 0:
				rule.Status = "missing_before"
			case right == 0:
				rule.Status = "missing_after"
			case slices.ContainsFunc(t.Files, func(f hiveFileChange) bool { return strings.HasPrefix(f.Path, prefix) }):
				rule.Status = "changed"
			}
			out.ProtectedTrees = append(out.ProtectedTrees, rule)
		}
		if !left {
			t.Status = "added"
		} else if !right {
			t.Status = "removed"
		}
		if a.Entry != b.Entry || !slices.Equal(a.Args, b.Args) {
			t.Start = &hiveChange[hiveStart]{hiveStart{a.Entry, append([]string{}, a.Args...)}, hiveStart{b.Entry, append([]string{}, b.Args...)}}
		}
		if !left || !right || t.Start != nil || len(t.Files) != 0 {
			out.Targets = append(out.Targets, t)
		}
	}
	return out, nil
}

func sortedRequirements(names []string) []string {
	out := append([]string{}, names...)
	slices.Sort(out)
	return slices.Compact(out)
}

func compareHiveFiles(before, after []bundleFile) []hiveFileChange {
	all := map[string][2]*bundleFile{}
	for i, files := range [][]bundleFile{before, after} {
		for _, f := range files {
			row := all[f.Path]
			row[i] = &f
			all[f.Path] = row
		}
	}
	out := []hiveFileChange{}
	for path, entry := range all {
		if entry[0] == nil || entry[1] == nil || *entry[0] != *entry[1] {
			out = append(out, hiveFileChange{path, entry[0], entry[1]})
		}
	}
	slices.SortFunc(out, func(a, b hiveFileChange) int { return strings.Compare(a.Path, b.Path) })
	return out
}
