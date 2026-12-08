package main

import (
	"archive/zip"
	"bytes"
	"crypto/sha256"
	"debug/elf"
	"encoding/binary"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"testing"
)

func testRecoveredHive(t *testing.T, data string) string {
	t.Helper()
	return testRecoveredHiveTarget(t, data, "amd64", elf.EM_X86_64)
}

func testRecoveredHiveTarget(t *testing.T, data, arch string, machine elf.Machine, extraRequirements ...string) string {
	t.Helper()
	return testRecoveredHiveBuild(t, data, arch, machine, 0, extraRequirements...)
}

func testRecoveredHiveBuild(t *testing.T, data, arch string, machine elf.Machine, launcherStamp byte, extraRequirements ...string) string {
	t.Helper()
	return testRecoveredHiveContent(t, data, arch, machine, launcherStamp, "", extraRequirements...)
}

func testRecoveredHiveContent(t *testing.T, data, arch string, machine elf.Machine, launcherStamp byte, examples string, extraRequirements ...string) string {
	t.Helper()
	tmp := t.TempDir()
	executable, err := os.Create(filepath.Join(tmp, "original"))
	if err != nil {
		t.Fatal(err)
	}
	defer executable.Close()
	var header [64]byte
	copy(header[:], "\x7fELF")
	header[4], header[5] = byte(elf.ELFCLASS64), byte(elf.ELFDATA2LSB)
	binary.LittleEndian.PutUint16(header[16:], uint16(elf.ET_EXEC))
	binary.LittleEndian.PutUint16(header[18:], uint16(machine))
	header[63] = launcherStamp
	if _, err := executable.Write(header[:]); err != nil {
		t.Fatal(err)
	}
	z := zip.NewWriter(executable)
	z.SetOffset(int64(len(header)))
	digest := fmt.Sprintf("%x", sha256.Sum256([]byte(data)))
	member, err := z.Create("blobs/" + digest)
	if err != nil {
		t.Fatal(err)
	}
	if _, err := member.Write([]byte(data)); err != nil {
		t.Fatal(err)
	}
	spec := bundleManifest{Format: "bpack", Version: 1, Edition: "0.38",
		ExternalRequirements: append([]string{"A compatible linux/" + arch + " system ABI"}, extraRequirements...),
		Targets: []bundleTarget{{OS: "linux", Arch: arch, Entry: "@bir", Args: []string{"program.bir"},
			Files: []bundleFile{
				{Path: "program.bir", SHA256: digest, Size: int64(len(data))},
				{Path: "native/library.so", SHA256: digest, Size: int64(len(data))},
			}}}}
	if examples != "" {
		contract, err := json.Marshal(nativeContract{digest, []byte(examples)})
		if err != nil {
			t.Fatal(err)
		}
		hash := fmt.Sprintf("%x", sha256.Sum256(contract))
		member, err := z.Create("blobs/" + hash)
		if err != nil {
			t.Fatal(err)
		}
		if _, err := member.Write(contract); err != nil {
			t.Fatal(err)
		}
		files := &spec.Targets[0].Files
		*files = append(*files, bundleFile{Path: nativeContractPath, SHA256: hash, Size: int64(len(contract))})
	}
	manifest, err := z.Create("bpack.json")
	if err != nil {
		t.Fatal(err)
	}
	if err := json.NewEncoder(manifest).Encode(spec); err != nil {
		t.Fatal(err)
	}
	if err := z.Close(); err != nil {
		t.Fatal(err)
	}
	if _, err := executable.WriteString(nativeHiveTrailer); err != nil {
		t.Fatal(err)
	}
	st, err := executable.Stat()
	if err != nil {
		t.Fatal(err)
	}
	recovered := filepath.Join(tmp, "recovered.hive")
	if err := recoverNativeSnapshot(executable, st.Size(), recovered, "", false, false); err != nil {
		t.Fatal(err)
	}
	return recovered
}

func TestDiffHiveCanVerifyAndCompareAnEmbeddedNativeLayer(t *testing.T) {
	old := testRecoveredHive(t, "previous")
	next := testRecoveredHive(t, "replacement")
	var out bytes.Buffer
	if err := diffHiveLayers(old, next, true, &out); err != nil {
		t.Fatal(err)
	}
	var report hiveDiff
	if err := json.Unmarshal(out.Bytes(), &report); err != nil {
		t.Fatal(err)
	}
	if len(report.Targets) != 1 || len(report.Targets[0].Files) != 1 ||
		report.Targets[0].Files[0].Path != "app" || report.Embedded == nil ||
		len(report.Embedded.Targets) != 1 || len(report.Embedded.Targets[0].Files) != 2 ||
		report.Embedded.Targets[0].Files[0].Path != "native/library.so" {
		t.Fatalf("unexpected report: %s", out.Bytes())
	}
	out.Reset()
	if err := diffHiveLayers(old, old, true, &out); err != nil {
		t.Fatal(err)
	}
	if err := json.Unmarshal(out.Bytes(), &report); err != nil || len(report.Targets) != 0 ||
		report.Embedded == nil || len(report.Embedded.Targets) != 0 {
		t.Fatalf("identical snapshots: %s, %v", out.Bytes(), err)
	}
	out.Reset()
	ordinary := writeTestBundle(t, []byte("only an ordinary app"), "linux", "app")
	if err := diffHiveLayers(old, ordinary, true, &out); err == nil || out.Len() != 0 {
		t.Fatalf("unverified embedded layer gave output: %s, %v", out.Bytes(), err)
	}
}

func TestDiffHivePinnedWholeSnapshotReportsOnlyChangedTarget(t *testing.T) {
	dir := t.TempDir()
	oldX64 := testRecoveredHive(t, "previous")
	newX64 := testRecoveredHive(t, "replacement")
	arm := testRecoveredHiveTarget(t, "unchanged ARM", "arm64", elf.EM_AARCH64)
	receipt := func(file string) string {
		t.Helper()
		raw, err := os.ReadFile(file)
		if err != nil {
			t.Fatal(err)
		}
		return fmt.Sprintf("%x", sha256.Sum256(raw))
	}
	combine := func(name, first, second string) string {
		t.Helper()
		name = filepath.Join(dir, name)
		if err := combineBundles(name, []string{
			"--expect-sha256", receipt(first), first, "--expect-sha256", receipt(second), second,
		}); err != nil {
			t.Fatal(err)
		}
		return name
	}
	before, after := combine("old.hive", oldX64, arm), combine("new.hive", arm, newX64)
	opts := hiveDiffOptions{nested: true, requireSame: true,
		beforeDigest: receipt(before), afterDigest: receipt(after)}
	var out bytes.Buffer
	if err := diffHiveWithOptions(before, after, opts, &out); err != errHiveDifference {
		t.Fatalf("changed program did not stop gate: %v", err)
	}
	var report hiveDiff
	if err := json.Unmarshal(out.Bytes(), &report); err != nil || len(report.Targets) != 1 ||
		report.Targets[0].Arch != "amd64" || report.Embedded == nil ||
		len(report.Embedded.Targets) != 1 || report.Embedded.Targets[0].Arch != "amd64" ||
		len(report.Embedded.Targets[0].Files) != 2 {
		t.Fatalf("expected only the changed nested target: %s (%v)", out.Bytes(), err)
	}
	out.Reset()
	same := opts
	same.afterDigest = same.beforeDigest
	if err := diffHiveWithOptions(before, before, same, &out); err != nil {
		t.Fatalf("identical whole snapshots differ: %v", err)
	}
	for _, test := range []struct {
		opts hiveDiffOptions
		want string
	}{
		{hiveDiffOptions{nested: true}, "requires both Hive receipts"},
		{hiveDiffOptions{nested: true, beforeDigest: opts.beforeDigest}, "requires both Hive receipts"},
		{hiveDiffOptions{nested: true, beforeDigest: opts.beforeDigest, afterDigest: opts.beforeDigest}, "SHA-256 mismatch"},
		{hiveDiffOptions{nested: true, beforeDigest: opts.beforeDigest, afterDigest: opts.afterDigest, libraryNames: true}, "requires single-target"},
	} {
		out.Reset()
		if err := diffHiveWithOptions(before, after, test.opts, &out); err == nil ||
			!strings.Contains(err.Error(), test.want) || out.Len() != 0 {
			t.Fatalf("wanted %q without partial report: %s, %v", test.want, out.Bytes(), err)
		}
	}
	scoped := hiveDiffOptions{nested: true, requireEmbedded: true,
		beforeDigest: opts.beforeDigest, afterDigest: opts.afterDigest}
	scoped.target = "linux/arm64"
	out.Reset()
	if err := diffHiveWithOptions(before, after, scoped, &out); err != nil {
		t.Fatalf("change to amd64 should not block an arm64-only gate: %v", err)
	}
	report = hiveDiff{}
	if err := json.Unmarshal(out.Bytes(), &report); err != nil ||
		report.SelectedTarget != scoped.target || report.changed() || report.Embedded == nil {
		t.Fatalf("expected explicitly scoped no-change report: %s (%v)", out.Bytes(), err)
	}
	out.Reset()
	scoped.target = "linux/amd64"
	if err := diffHiveWithOptions(before, after, scoped, &out); err != errHiveDifference {
		t.Fatalf("changed selected payload did not stop gate: %v", err)
	}
	report = hiveDiff{}
	if err := json.Unmarshal(out.Bytes(), &report); err != nil || report.SelectedTarget != scoped.target ||
		report.Embedded == nil || len(report.Embedded.Targets) != 1 || report.Embedded.Targets[0].Arch != "amd64" {
		t.Fatalf("expected only selected target in report: %s (%v)", out.Bytes(), err)
	}
	scoped.target = "linux/arm64"
	out.Reset()
	scoped.afterDigest = receipt(arm)
	if err := diffHiveWithOptions(before, arm, scoped, &out); err != nil {
		t.Fatalf("comparison with the same single-target image: %v", err)
	}
	scoped.afterDigest = opts.afterDigest
	scoped.target = "windows/amd64"
	out.Reset()
	if err := diffHiveWithOptions(before, after, scoped, &out); err == nil ||
		!strings.Contains(err.Error(), "no exact target windows/amd64") || out.Len() != 0 {
		t.Fatalf("unknown target must fail without a partial report: %s, %v", out.Bytes(), err)
	}
	if receipt(before) != opts.beforeDigest || receipt(after) != opts.afterDigest {
		t.Fatal("original archive changed")
	}
}

func TestEmbeddedRolloutPolicyAllowsOnlyTheOuterExecutableToDiffer(t *testing.T) {
	approved := testRecoveredHive(t, "approved program")
	engine := testRecoveredHiveBuild(t, "approved program", "amd64", elf.EM_X86_64, 1)
	modified := testRecoveredHiveBuild(t, "changed program", "amd64", elf.EM_X86_64, 1)
	external := testRecoveredHiveBuild(t, "approved program", "amd64", elf.EM_X86_64, 1, "rates service")
	receipt := func(file string) string {
		t.Helper()
		raw, err := os.ReadFile(file)
		if err != nil {
			t.Fatal(err)
		}
		return fmt.Sprintf("%x", sha256.Sum256(raw))
	}
	args := func(policy string, target string) []string {
		return []string{policy, "--expect-before-sha256", receipt(approved),
			"--expect-after-sha256", receipt(target), approved, target}
	}
	apply := func(argv []string, out *bytes.Buffer) error {
		t.Helper()
		var opts hiveDiffOptions
		before, after, ok := opts.parse(argv)
		if !ok {
			return fmt.Errorf("invalid flags")
		}
		return diffHiveWithOptions(before, after, opts, out)
	}
	var out, strict bytes.Buffer
	if err := apply(args("--require-same-embedded", engine), &out); err != nil {
		t.Fatal(err)
	}
	if err := apply(append([]string{"--embedded-native"}, args("--require-same", engine)...), &strict); err != errHiveDifference {
		t.Fatalf("whole release equality did not detect the new launcher: %v", err)
	}
	var report hiveDiff
	if err := json.Unmarshal(out.Bytes(), &report); err != nil || len(report.Targets) != 1 ||
		report.Embedded == nil || report.Embedded.changed() || !bytes.Equal(out.Bytes(), strict.Bytes()) {
		t.Fatalf("expected the same report with only an outer change, %s: %v", out.Bytes(), err)
	}
	for _, rejected := range []string{modified, external} {
		out.Reset()
		if err := apply(args("--require-same-embedded", rejected), &out); err != errHiveDifference || out.Len() == 0 {
			t.Fatalf("embedded change gave wrong result: %s %v", out.Bytes(), err)
		}
	}
	out.Reset()
	wrong := args("--require-same-embedded", engine)
	wrong[4] = receipt(approved)
	if err := apply(wrong, &out); err == nil || !strings.Contains(err.Error(), "SHA-256 mismatch") || out.Len() != 0 {
		t.Fatalf("bad receipt gave output: %s %v", out.Bytes(), err)
	}
	for _, bad := range [][]string{
		{"--require-same-embedded", approved, engine},
		append([]string{"--require-same"}, args("--require-same-embedded", engine)...),
		append([]string{"--require-same-embedded"}, args("--require-same-embedded", engine)...),
	} {
		var opts hiveDiffOptions
		if _, _, accepted := opts.parse(bad); accepted {
			t.Fatalf("accepted insufficient or conflicting policy flags: %v", bad)
		}
	}
}

func TestExportFileFromExactNestedHiveTarget(t *testing.T) {
	x64 := testRecoveredHive(t, "original x64 library")
	arm := testRecoveredHiveTarget(t, "original arm64 library", "arm64", elf.EM_AARCH64)
	digest := func(path string) string {
		t.Helper()
		data, err := os.ReadFile(path)
		if err != nil {
			t.Fatal(err)
		}
		return fmt.Sprintf("%x", sha256.Sum256(data))
	}
	dir := t.TempDir()
	combined := filepath.Join(dir, "combined.hive")
	if err := combineBundles(combined, []string{
		"--expect-sha256", digest(arm), arm, "--expect-sha256", digest(x64), x64,
	}); err != nil {
		t.Fatal(err)
	}
	read := func(path, target, receipt, member, output string) error {
		return exportHiveFile([]string{"--embedded-native", "--target", target, "--expect-sha256",
			receipt, path, member, "-o", output})
	}
	outerReceipt := digest(combined)
	for _, test := range []struct{ path, arch, want string }{
		{x64, "amd64", "original x64 library"}, {combined, "amd64", "original x64 library"},
		{combined, "arm64", "original arm64 library"},
	} {
		result := filepath.Join(t.TempDir(), "copied.so")
		if err := read(test.path, "linux/"+test.arch, digest(test.path), "native/library.so", result); err != nil {
			t.Fatal(err)
		}
		if content, err := os.ReadFile(result); err != nil || string(content) != test.want {
			t.Fatalf("wrong output: %q, %v", content, err)
		}
		if err := read(test.path, "linux/"+test.arch, digest(test.path), "native/library.so", result); err == nil {
			t.Fatal("overwrote an existing result")
		}
	}
	result := filepath.Join(dir, "must-not-exist")
	for _, test := range []struct{ target, receipt, member, want string }{
		{"linux/amd64", strings.Repeat("0", 64), "native/library.so", "SHA-256 mismatch"},
		{"darwin/arm64", outerReceipt, "native/library.so", "no exact target"},
		{"linux/amd64", outerReceipt, "native/not-here.so", "not declared"},
		{"linux/amd64", outerReceipt, "../outside.so", "E_USAGE"},
	} {
		err := read(combined, test.target, test.receipt, test.member, result)
		if err == nil || !strings.Contains(err.Error(), test.want) {
			t.Fatalf("wanted %q, got %v", test.want, err)
		}
		if _, err := os.Stat(result); !os.IsNotExist(err) {
			t.Fatal("a denied read created an output")
		}
	}
	if digest(combined) != outerReceipt {
		t.Fatal("export modified the original Hive")
	}
}

func TestScopedDiffRequiresAnExplicitEmbeddedReceiptPair(t *testing.T) {
	digest := strings.Repeat("a", 64)
	base := []string{"--target", "linux/amd64", "--expect-before-sha256", digest, "--expect-after-sha256", digest}
	for _, test := range []struct {
		flags []string
		ok    bool
	}{
		{base, false},
		{append(slices.Clone(base), "--embedded-native"), true},
		{append(slices.Clone(base), "--require-same-embedded"), true},
		{append(slices.Clone(base), "--embedded-native", "--require-same"), false},
		{append(slices.Clone(base), "--embedded-native", "--library-names"), false},
		{append(slices.Clone(base), "--embedded-native", "--target", "linux/arm64"), false},
		{[]string{"--embedded-native", "--target", "linux/amd64"}, false},
		{[]string{"--require-same-embedded", "--target", "linux/amd64", "--expect-before-sha256", digest}, false},
	} {
		var opts hiveDiffOptions
		_, _, ok := opts.parse(append(slices.Clone(test.flags), "old.hive", "new.hive"))
		if ok != test.ok {
			t.Fatalf("target parse %v = %t; want %t", test.flags, ok, test.ok)
		}
	}
}
