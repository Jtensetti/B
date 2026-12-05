package main

import (
	"encoding/json"
	"fmt"
	"io"
	"slices"
	"strings"
)

const diffHiveUsage = "bvm diff-hive BEFORE.hive AFTER.hive"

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

type hiveDiff struct {
	Edition      *hiveChange[string]   `json:"edition,omitempty"`
	Requirements *hiveChange[[]string] `json:"external_requirements,omitempty"`
	Targets      []hiveTargetChange    `json:"targets"`
}

// Compare archive contents and declared requirements, not ZIP encoding or implementation behavior.
func diffHive(before, after string, output io.Writer) error {
	old, _, err := inspectHiveManifest(before, true, false, "")
	if err != nil {
		return fmt.Errorf("before Hive: %w", err)
	}
	next, _, err := inspectHiveManifest(after, true, false, "")
	if err != nil {
		return fmt.Errorf("after Hive: %w", err)
	}
	result, err := compareHiveManifests(old, next)
	if err != nil {
		return err
	}
	e := json.NewEncoder(output)
	e.SetIndent("", "  ")
	return e.Encode(result)
}

func compareHiveManifests(before, after *bundleManifest) (hiveDiff, error) {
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
	for _, k := range targets {
		a, left := old[k]
		b, right := next[k]
		t := hiveTargetChange{OS: k.os, Arch: k.arch, Status: "changed", Files: compareHiveFiles(a.Files, b.Files)}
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
