package main

import (
	"debug/buildinfo"
	"debug/elf"
	"errors"
	"os"
	"strings"
)

// Recognize the original Bee engine without executing it. ELF identity and
// the engine build settings must agree before declaring a pure snapshot target.
func verifiedArchivedExecutable(source *os.File) (*bundleManifest, error) {
	native, err := hasNativeHiveTrailer(source)
	if err != nil {
		return nil, err
	}
	if native {
		return verifiedNativeSnapshot(source)
	}
	raw, ok := readEmbedded(source, maxCompactBIR)
	if !ok {
		return nil, errors.New("expected a Bee executable with an embedded program")
	}
	program := loadProgram(raw)
	if strings.TrimSpace(program.Edition) == "" || usesNativeProvider(program) {
		return nil, errors.New("exact pure Bee recovery needs an explicit edition and no native libraries")
	}
	engine, err := elf.NewFile(source)
	if err != nil || engine.Class != elf.ELFCLASS64 || engine.Data != elf.ELFDATA2LSB ||
		(engine.Type != elf.ET_EXEC && engine.Type != elf.ET_DYN) {
		return nil, errors.New("exact executable snapshots currently require a Linux ELF Bee engine")
	}
	arch := map[elf.Machine]string{elf.EM_X86_64: "amd64", elf.EM_AARCH64: "arm64"}[engine.Machine]
	info, err := buildinfo.Read(source)
	if arch == "" || err != nil || info.Path != "b-lang/bvm" {
		return nil, errors.New("unsupported Bee engine or architecture for an exact executable snapshot")
	}
	settings := map[string]string{}
	for _, entry := range info.Settings {
		settings[entry.Key] = entry.Value
	}
	if settings["GOOS"] != "linux" || settings["GOARCH"] != arch {
		return nil, errors.New("Bee engine build settings do not match the Linux executable header")
	}
	return &bundleManifest{
		Format: "bpack", Version: 1, Edition: program.Edition,
		ExternalRequirements: []string{"A compatible linux/" + arch + " system ABI"},
		Targets:              []bundleTarget{{OS: "linux", Arch: arch}},
	}, nil
}
