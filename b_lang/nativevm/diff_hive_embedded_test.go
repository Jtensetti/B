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
	"testing"
)

func testRecoveredHive(t *testing.T, data string) string {
	t.Helper()
	return testRecoveredHiveTarget(t, data, "amd64", elf.EM_X86_64)
}

func testRecoveredHiveTarget(t *testing.T, data, arch string, machine elf.Machine, extraRequirements ...string) string {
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
	manifest, err := z.Create("bpack.json")
	if err != nil {
		t.Fatal(err)
	}
	spec := bundleManifest{Format: "bpack", Version: 1, Edition: "0.38",
		ExternalRequirements: append([]string{"A compatible linux/" + arch + " system ABI"}, extraRequirements...),
		Targets: []bundleTarget{{OS: "linux", Arch: arch, Entry: "@bir", Args: []string{"program.bir"},
			Files: []bundleFile{
				{Path: "program.bir", SHA256: digest, Size: int64(len(data))},
				{Path: "native/library.so", SHA256: digest, Size: int64(len(data))},
			}}}}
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
	if err := recoverNativeSnapshot(executable, st.Size(), recovered, "", false); err != nil {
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
