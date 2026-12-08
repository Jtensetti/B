package main

import (
	"bytes"
	"crypto/sha256"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"runtime"
	"slices"
	"testing"
)

func TestHiveDiffReportsOnlyVerifiedPayloadChanges(t *testing.T) {
	old := writeTestBundle(t, []byte("first delivery"), runtime.GOOS, "bin/client")
	next := writeTestBundle(t, []byte("second delivery"), runtime.GOOS, "bin/client")
	var out bytes.Buffer
	if err := diffHive(old, next, &out); err != nil {
		t.Fatal(err)
	}
	var report hiveDiff
	if err := json.Unmarshal(out.Bytes(), &report); err != nil {
		t.Fatal(err)
	}
	if len(report.Targets) != 1 || report.Targets[0].Status != "changed" || report.Targets[0].Start != nil ||
		len(report.Targets[0].Files) != 1 || report.Targets[0].Files[0].Path != "bin/client" ||
		report.Targets[0].Files[0].Before.SHA256 == report.Targets[0].Files[0].After.SHA256 {
		t.Fatalf("unexpected report: %s", out.Bytes())
	}
	out.Reset()
	if err := diffHive(old, old, &out); err != nil {
		t.Fatal(err)
	}
	if err := json.Unmarshal(out.Bytes(), &report); err != nil || len(report.Targets) != 0 {
		t.Fatalf("identical manifest: %s, %v", out.Bytes(), err)
	}
	out.Reset()
	if err := os.WriteFile(next, []byte("not a Hive"), 0600); err != nil {
		t.Fatal(err)
	}
	if err := diffHive(old, next, &out); err == nil || out.Len() != 0 {
		t.Fatalf("invalid Hive gave a report: %s, %v", out.Bytes(), err)
	}
}

func TestHiveDiffIncludesEntryModeRequirementsAndPlatformChanges(t *testing.T) {
	a := bundleTarget{OS: "linux", Arch: "amd64", Entry: "bin/client", Args: []string{"old"},
		Files: []bundleFile{{Path: "bin/client", SHA256: "same", Size: 1, Executable: true}, {Path: "z", SHA256: "same", Size: 1}}}
	b := a
	b.Args = []string{"new"}
	b.Files = []bundleFile{{Path: "bin/client", SHA256: "same", Size: 1, Executable: true}, {Path: "z", SHA256: "same", Size: 1, Executable: true}}
	old := &bundleManifest{Edition: "0.37", ExternalRequirements: []string{"old service"}, Targets: []bundleTarget{a}}
	next := &bundleManifest{Edition: "0.38", ExternalRequirements: []string{"new service"},
		Targets: []bundleTarget{{OS: "windows", Arch: "amd64", Entry: "client.exe"}, b}}
	diff, err := compareHiveManifests(old, next)
	if err != nil || diff.Edition == nil || diff.Edition.After != "0.38" || diff.Requirements == nil || diff.Requirements.Before[0] != "old service" ||
		len(diff.Targets) != 2 || diff.Targets[0].OS != "linux" || diff.Targets[1].Status != "added" {
		t.Fatalf("unexpected report: %+v, %v", diff, err)
	}
	mod := diff.Targets[0]
	if mod.Start == nil || mod.Start.After.Args[0] != "new" || len(mod.Files) != 1 ||
		mod.Files[0].Path != "z" || mod.Files[0].Before.Executable || !mod.Files[0].After.Executable {
		t.Fatalf("missing changed argument or file mode: %+v", mod)
	}
	old.Targets = append(old.Targets, a)
	if _, err := compareHiveManifests(old, next); err == nil {
		t.Fatal("duplicate target accepted")
	}
}

func TestProtectedHiveFilesCoverEveryTarget(t *testing.T) {
	const path = "data/zone"
	old := &bundleManifest{Targets: []bundleTarget{
		{OS: "linux", Arch: "amd64", Files: []bundleFile{{Path: path, SHA256: "v1", Size: 3}, {Path: "other"}}},
		{OS: "windows", Arch: "amd64", Files: []bundleFile{{Path: path, SHA256: "v1", Size: 3}}},
	}}
	next := &bundleManifest{Targets: []bundleTarget{
		{OS: "linux", Arch: "amd64", Files: []bundleFile{{Path: path, SHA256: "v1", Size: 3}, {Path: "other", Executable: true}}},
		{OS: "darwin", Arch: "arm64", Files: []bundleFile{{Path: path, SHA256: "v1", Size: 3}}},
	}}
	diff, err := compareHiveManifests(old, next, path, "data/missing")
	if err != nil {
		t.Fatal(err)
	}
	want := []hiveProtectedFile{
		{"darwin", "arm64", "data/missing", "missing_both"},
		{"darwin", "arm64", path, "missing_before"},
		{"linux", "amd64", "data/missing", "missing_both"},
		{"linux", "amd64", path, "same"},
		{"windows", "amd64", "data/missing", "missing_both"},
		{"windows", "amd64", path, "missing_after"},
	}
	if len(diff.ProtectedFiles) != len(want) {
		t.Fatalf("incomplete file policy: %+v", diff.ProtectedFiles)
	}
	for i, entry := range want {
		if diff.ProtectedFiles[i] != entry {
			t.Fatalf("protected file %d: got %+v, want %+v", i, diff.ProtectedFiles[i], entry)
		}
	}
}

func TestPinnedHiveFilePolicyChecksBytesAndReceipts(t *testing.T) {
	old := writeTestBundle(t, []byte("same size v1"), runtime.GOOS, "bin/client")
	next := writeTestBundle(t, []byte("same size v2"), runtime.GOOS, "bin/client")
	pin := func(path string) string {
		data, err := os.ReadFile(path)
		if err != nil {
			t.Fatal(err)
		}
		return fmt.Sprintf("%x", sha256.Sum256(data))
	}
	args := []string{"--require-same-file", "bin/client", "--expect-before-sha256", pin(old),
		"--expect-after-sha256", pin(next), old, next}
	var opts hiveDiffOptions
	_, _, ok := opts.parse(args)
	if !ok {
		t.Fatal("invalid file policy syntax")
	}
	var out bytes.Buffer
	if err := diffHiveWithOptions(old, next, opts, &out); !errors.Is(err, errHiveDifference) || !bytes.Contains(out.Bytes(), []byte("\"status\": \"changed\"")) {
		t.Fatalf("changed protected file: %s; %v", out.Bytes(), err)
	}
	out.Reset()
	opts.afterDigest = pin(old)
	if err := diffHiveWithOptions(old, old, opts, &out); err != nil ||
		!bytes.Contains(out.Bytes(), []byte("\"status\": \"same\"")) {
		t.Fatalf("unchanged protected file: %s; %v", out.Bytes(), err)
	}
	out.Reset()
	if err := diffHiveWithOptions(old, next, opts, &out); err == nil || errors.Is(err, errHiveDifference) || out.Len() != 0 {
		t.Fatalf("wrong receipt emitted a report or passed: %s; %v", out.Bytes(), err)
	}
	for _, flags := range [][]string{
		{"--require-same-file", "bin/client", old, next},
		append([]string{"--require-same"}, args...),
		append([]string{"--require-same-file", "bin/client"}, args...),
		append([]string{"--require-same-file", "../not-a-member"}, args...),
	} {
		var opts hiveDiffOptions
		if _, _, ok := opts.parse(flags); ok {
			t.Fatalf("accepted unsupported policy: %v", flags)
		}
	}
}

func TestProtectedHiveTreeTracksMembersNotSiblingPaths(t *testing.T) {
	runtimeFile := bundleFile{Path: "host/runtime/bin/java", SHA256: "same", Size: 3, Executable: true}
	bundle := func(targets ...bundleTarget) *bundleManifest { return &bundleManifest{Targets: targets} }
	target := func(os string, files ...bundleFile) bundleTarget {
		return bundleTarget{OS: os, Arch: "amd64", Files: files}
	}
	before := bundle(target("linux", runtimeFile, bundleFile{Path: "host/runtime-old/extra"}),
		target("windows", runtimeFile))
	after := bundle(target("linux", runtimeFile, bundleFile{Path: "host/runtime-old/other"}),
		target("windows", runtimeFile, bundleFile{Path: "host/runtime/new.txt"}),
		target("darwin", runtimeFile))
	got, err := compareHiveManifestsWithPolicy(before, after, nil, []string{"host/runtime"})
	want := []hiveProtectedTree{
		{"darwin", "amd64", "host/runtime", "missing_before", 0, 1},
		{"linux", "amd64", "host/runtime", "same", 1, 1},
		{"windows", "amd64", "host/runtime", "changed", 1, 2},
	}
	if err != nil || !slices.Equal(got.ProtectedTrees, want) {
		t.Fatalf("got %+v, want %+v; %v", got.ProtectedTrees, want, err)
	}
	unlocked := runtimeFile
	unlocked.Executable = false
	got, err = compareHiveManifestsWithPolicy(after, bundle(target("linux", unlocked)), nil, []string{"host/runtime"})
	if err != nil || got.ProtectedTrees[0].Status != "missing_after" || got.ProtectedTrees[1].Status != "changed" {
		t.Fatalf("missing runtime and changed executable mode: %+v; %v", got.ProtectedTrees, err)
	}
}

func TestPinnedHiveTreePolicyChecksReceiptsAndEmptyTrees(t *testing.T) {
	old := writeTestBundle(t, []byte("v1"), runtime.GOOS, "host/runtime/bin/java")
	next := writeTestBundle(t, []byte("v2"), runtime.GOOS, "host/runtime/bin/java")
	pin := func(path string) string {
		data, err := os.ReadFile(path)
		if err != nil {
			t.Fatal(err)
		}
		return fmt.Sprintf("%x", sha256.Sum256(data))
	}
	args := []string{"--require-same-tree", "host/runtime", "--expect-before-sha256", pin(old), "--expect-after-sha256", pin(next), old, next}
	var opts hiveDiffOptions
	if _, _, ok := opts.parse(args); !ok {
		t.Fatal("tree rule rejected")
	}
	var out bytes.Buffer
	if err := diffHiveWithOptions(old, next, opts, &out); !errors.Is(err, errHiveDifference) || !bytes.Contains(out.Bytes(), []byte(`"protected_trees"`)) {
		t.Fatalf("changed member: %s; %v", out.Bytes(), err)
	}
	opts.requireTrees = []string{"host/runtime-old"}
	out.Reset()
	if err := diffHiveWithOptions(old, next, opts, &out); !errors.Is(err, errHiveDifference) || !bytes.Contains(out.Bytes(), []byte(`"missing_both"`)) {
		t.Fatalf("empty trees: %s; %v", out.Bytes(), err)
	}
	opts.afterDigest = pin(old)
	out.Reset()
	if err := diffHiveWithOptions(old, next, opts, &out); err == nil || errors.Is(err, errHiveDifference) || out.Len() != 0 {
		t.Fatalf("invalid receipt: %s; %v", out.Bytes(), err)
	}
	for _, invalid := range [][]string{
		{"--require-same-tree", "host/runtime", old, next},
		append([]string{"--require-same-embedded"}, args...),
		append([]string{"--require-same-tree", "../runtime"}, args...),
	} {
		var bad hiveDiffOptions
		if _, _, ok := bad.parse(invalid); ok {
			t.Fatalf("accepted invalid rule: %v", invalid)
		}
	}
}
