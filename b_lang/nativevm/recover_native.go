package main

import (
	"archive/zip"
	"crypto/sha256"
	"debug/elf"
	"encoding/binary"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"slices"
)

func recoverNativeSnapshot(source *os.File, size int64, output, expectedSHA string, compress, newOnly bool) error {
	return writeExecutableSnapshot(source, size, output, expectedSHA, compress, newOnly, verifiedNativeSnapshot)
}

func writeExecutableSnapshot(source *os.File, size int64, output, expectedSHA string, compress, newOnly bool,
	verify func(*os.File) (*bundleManifest, error),
) error {
	// Copy the complete original executable. That keeps the original engine,
	// native dependencies and contract together without relinking anything.
	digest := sha256.New()
	read, err := io.Copy(digest, io.NewSectionReader(source, 0, size))
	if err != nil {
		return err
	}
	if read != size {
		return errors.New("standalone size changed during recovery")
	}
	sum := fmt.Sprintf("%x", digest.Sum(nil))
	if expectedSHA != "" && sum != expectedSHA {
		return fmt.Errorf("Hive SHA-256 mismatch: expected %s, got %s", expectedSHA, sum)
	}
	embedded, err := verify(source)
	if err != nil {
		return err
	}
	target := &embedded.Targets[0]

	manifest := bundleManifest{
		Format: embedded.Format, Version: embedded.Version, Edition: embedded.Edition,
		ExternalRequirements: embedded.ExternalRequirements,
		Targets: []bundleTarget{{OS: target.OS, Arch: target.Arch, Entry: snapshotEntry(target.OS), Args: []string{},
			Files: []bundleFile{{Path: snapshotEntry(target.OS), SHA256: sum, Size: size, Executable: true}}}},
	}
	temp, err := os.CreateTemp(filepath.Dir(output), ".bee-recover-native-*")
	if err != nil {
		return err
	}
	defer os.Remove(temp.Name())
	defer temp.Close()
	writer := zip.NewWriter(temp)
	method := uint16(zip.Store)
	if compress {
		method = zip.Deflate
	}
	member, err := writer.CreateHeader(&zip.FileHeader{Name: "blobs/" + sum, Method: method})
	if err != nil {
		return err
	}
	digest.Reset()
	n, err := io.Copy(io.MultiWriter(member, digest), io.NewSectionReader(source, 0, size))
	if err != nil {
		return err
	}
	if n != size || fmt.Sprintf("%x", digest.Sum(nil)) != sum {
		return errors.New("standalone bytes changed during recovery")
	}
	metadata, err := writer.Create("bpack.json")
	if err != nil {
		return err
	}
	if err = json.NewEncoder(metadata).Encode(manifest); err != nil {
		return err
	}
	if err = writer.Close(); err != nil {
		return err
	}
	if err = temp.Close(); err != nil {
		return err
	}
	return publishRecovered(temp.Name(), output, newOnly)
}

// Inspect the embedded archive's native target without starting the executable
// or decompressing payloads. The caller still verifies any data it consumes.
func openNativeSnapshot(source *os.File) (*bundle, error) {
	marker, err := hasNativeHiveTrailer(source)
	if err != nil {
		return nil, err
	}
	if !marker {
		return nil, errors.New("expected a Bee executable with embedded native libraries")
	}
	b, err := openBundleFile(source)
	if err != nil {
		return nil, err
	}
	if len(b.manifest.Targets) != 1 {
		return nil, errors.New("native snapshot requires exactly one embedded target")
	}
	target := &b.manifest.Targets[0]
	machines := map[string]elf.Machine{"amd64": elf.EM_X86_64, "arm64": elf.EM_AARCH64}
	machine, known := machines[target.Arch]
	if !known || target.OS != "linux" || target.Entry != "@bir" {
		return nil, errors.New("unsupported embedded native target")
	}
	abi := "A compatible linux/" + target.Arch + " system ABI"
	if !slices.Contains(b.manifest.ExternalRequirements, abi) {
		return nil, errors.New("embedded native target does not declare its system ABI")
	}
	var header [20]byte
	if _, err := source.ReadAt(header[:], 0); err != nil {
		return nil, err
	}
	class := elf.Class(header[4])
	data := elf.Data(header[5])
	kind := elf.Type(binary.LittleEndian.Uint16(header[16:18]))
	observedMachine := elf.Machine(binary.LittleEndian.Uint16(header[18:20]))
	if string(header[:4]) != "\x7fELF" || class != elf.ELFCLASS64 || data != elf.ELFDATA2LSB ||
		observedMachine != machine || (kind != elf.ET_EXEC && kind != elf.ET_DYN) {
		return nil, errors.New("standalone ELF does not match the embedded target")
	}
	return b, nil
}

// Verify the embedded Bee archive and architecture without starting the executable.
func verifiedNativeSnapshot(source *os.File) (*bundleManifest, error) {
	b, err := openNativeSnapshot(source)
	if err != nil {
		return nil, err
	}
	target := &b.manifest.Targets[0]
	files, err := b.validateFiles(target)
	if err != nil {
		return nil, err
	}
	seen := map[string]bool{}
	for _, spec := range files {
		if !seen[spec.SHA256] {
			if err := b.writeBlob(io.Discard, spec); err != nil {
				return nil, err
			}
			seen[spec.SHA256] = true
		}
	}

	return &b.manifest, nil
}
