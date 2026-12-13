package main

import (
	"crypto/sha256"
	"debug/buildinfo"
	"debug/elf"
	"debug/macho"
	"debug/pe"
	"errors"
	"fmt"
	"os"
	"strings"
)

// Recognize the original Bee engine without executing it. The file header and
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
	tool := !ok
	var toolSize int64
	// Only a complete executable snapshot preserves the command interface.
	if !ok {
		raw, toolSize, ok = readToolPayload(source)
		if ok {
			compilerProgram(raw)
		}
	}
	if !ok {
		return nil, errors.New("expected a Bee executable with an embedded program")
	}
	program := loadProgram(raw)
	if strings.TrimSpace(program.Edition) == "" || usesNativeProvider(program) {
		return nil, errors.New("exact pure Bee recovery needs an explicit edition and no native libraries")
	}
	host, arch := archivedExecutablePlatform(source)
	info, err := buildinfo.Read(source)
	if arch == "" || err != nil || info.Path != "b-lang/bvm" {
		return nil, errors.New("unsupported Bee engine or architecture for an exact executable snapshot")
	}
	settings := map[string]string{}
	for _, entry := range info.Settings {
		settings[entry.Key] = entry.Value
	}
	if tool && !runnerSettings(settings, "bee_toolchain_v2") {
		// The initial runner accepted only uncompressed Comb.
		var header [len(compactMagic)]byte
		info, err := source.Stat()
		if err != nil {
			return nil, err
		}
		_, err = source.ReadAt(header[:], info.Size()-toolSize)
		if !runnerSettings(settings, "bee_toolchain") || err != nil || string(header[:]) == compactMagic {
			return nil, errors.New("incompatible compiler driver")
		}
	}
	if settings["GOOS"] != host || settings["GOARCH"] != arch {
		return nil, errors.New("Bee engine build settings do not match the executable header")
	}
	manifest := pureManifest(int64(len(raw)), fmt.Sprintf("%x", sha256.Sum256(raw)), program.Edition)
	manifest.ExternalRequirements = []string{snapshotABI(host, arch)}
	manifest.Targets[0].OS, manifest.Targets[0].Arch = host, arch
	return &manifest, nil
}

// Require a supported 64-bit executable image. Its platform must separately
// match the embedded Go build information; neither is an authenticity check.
func archivedExecutablePlatform(source *os.File) (string, string) {
	if file, err := elf.NewFile(source); err == nil && file.Class == elf.ELFCLASS64 &&
		file.Data == elf.ELFDATA2LSB && (file.Type == elf.ET_EXEC || file.Type == elf.ET_DYN) {
		return "linux", map[elf.Machine]string{elf.EM_X86_64: "amd64", elf.EM_AARCH64: "arm64"}[file.Machine]
	}
	if file, err := pe.NewFile(source); err == nil &&
		file.Characteristics&pe.IMAGE_FILE_EXECUTABLE_IMAGE != 0 && file.Characteristics&pe.IMAGE_FILE_DLL == 0 {
		if _, ok := file.OptionalHeader.(*pe.OptionalHeader64); ok {
			return "windows", map[uint16]string{pe.IMAGE_FILE_MACHINE_AMD64: "amd64", pe.IMAGE_FILE_MACHINE_ARM64: "arm64"}[file.Machine]
		}
	}
	if file, err := macho.NewFile(source); err == nil && file.Magic == macho.Magic64 &&
		file.Type == macho.TypeExec {
		return "darwin", map[macho.Cpu]string{macho.CpuAmd64: "amd64", macho.CpuArm64: "arm64"}[file.Cpu]
	}
	return "", ""
}

func exactSnapshotPlatform(host, arch string) bool {
	return (host == "linux" || host == "windows" || host == "darwin") && (arch == "amd64" || arch == "arm64")
}

func snapshotABI(host, arch string) string {
	return "A compatible " + host + "/" + arch + " system ABI"
}

func snapshotEntry(host string) string {
	if host == "windows" {
		return "app.exe"
	}
	return "app"
}
