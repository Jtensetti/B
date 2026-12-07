package main

import (
	"bytes"
	"debug/buildinfo"
	"debug/elf"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"slices"
	"strconv"
	"strings"
	"unicode/utf8"
)

const inspectGLIBCUsage = "bvm inspect-glibc [--embedded-native --target linux/ARCH] [--host-glibc VERSION] [--host-x86-level v1|v2|v3|v4] --expect-sha256 HEX INPUT"

type glibcVersion [3]uint32

func parseGLIBCVersion(s string) (glibcVersion, bool) {
	var v glibcVersion
	parts := strings.Split(s, ".")
	if len(parts) < 2 || len(parts) > len(v) {
		return v, false
	}
	for i, part := range parts {
		if part == "" || len(part) > 1 && part[0] == '0' {
			return glibcVersion{}, false
		}
		n, err := strconv.ParseUint(part, 10, 32)
		if err != nil {
			return glibcVersion{}, false
		}
		v[i] = uint32(n)
	}
	return v, true
}

func (v glibcVersion) String() string {
	if v[2] == 0 {
		return fmt.Sprintf("%d.%d", v[0], v[1])
	}
	return fmt.Sprintf("%d.%d.%d", v[0], v[1], v[2])
}

type inspectedGLIBCObject struct {
	Path        string   `json:"path"`
	SymbolFloor *string  `json:"glibc_symbol_floor"`
	OtherGLIBC  []string `json:"other_glibc_import_versions,omitempty"`
}

type inspectedGLIBC struct {
	Interpreter            string                 `json:"elf_interpreter,omitempty"`
	Target                 string                 `json:"target"`
	SymbolFloor            *string                `json:"glibc_symbol_floor"`
	HostGLIBC              string                 `json:"host_glibc,omitempty"`
	BelowFloor             *bool                  `json:"host_below_symbol_floor,omitempty"`
	Objects                []inspectedGLIBCObject `json:"objects"`
	EngineGOAMD64          string                 `json:"engine_goamd64_floor,omitempty"`
	HostX86Level           string                 `json:"host_x86_level,omitempty"`
	HostBelowEngineGOAMD64 *bool                  `json:"host_below_engine_goamd64_floor,omitempty"`
}

func glibcImports(file *elf.File, path string) (inspectedGLIBCObject, glibcVersion, error) {
	out := inspectedGLIBCObject{Path: path}
	var floor glibcVersion
	versions, err := mandatoryELFVersions(file)
	if err != nil {
		return out, floor, err
	}
	for _, version := range versions {
		v, ok := parseGLIBCVersion(strings.TrimPrefix(version, "GLIBC_"))
		if !ok {
			out.OtherGLIBC = append(out.OtherGLIBC, version)
		} else if out.SymbolFloor == nil || slices.Compare(v[:], floor[:]) > 0 {
			floor = v
			value := v.String()
			out.SymbolFloor = &value
		}
	}
	slices.Sort(out.OtherGLIBC)
	out.OtherGLIBC = slices.Compact(out.OtherGLIBC)
	return out, floor, nil
}

func readGLIBCLibrary(b *bundle, row bundleFile, machine elf.Machine) (inspectedGLIBCObject, glibcVersion, error) {
	var zero inspectedGLIBCObject
	tmp, err := os.CreateTemp("", ".bee-glibc-object-*")
	if err != nil {
		return zero, glibcVersion{}, err
	}
	defer os.Remove(tmp.Name())
	defer tmp.Close()
	if err := b.writeBlob(struct{ io.Writer }{tmp}, row); err != nil {
		return zero, glibcVersion{}, err
	}
	file, err := elf.NewFile(io.NewSectionReader(tmp, 0, row.Size))
	if err != nil {
		return zero, glibcVersion{}, err
	}
	defer file.Close()
	if file.Type != elf.ET_DYN || file.Class != elf.ELFCLASS64 || file.Data != elf.ELFDATA2LSB || file.Machine != machine {
		return zero, glibcVersion{}, errors.New("shared-library ELF does not match the embedded target")
	}
	return glibcImports(file, row.Path)
}

func x86Level(s string) bool {
	return s == "v1" || s == "v2" || s == "v3" || s == "v4"
}

// The Go baseline describes the engine, not its native providers or OS.
func engineGOAMD64(file *os.File) (string, error) {
	info, err := buildinfo.Read(file)
	if err != nil || info.Path != "b-lang/bvm" {
		return "", errors.New("no Bee engine Go build information")
	}
	settings := make(map[string]string)
	for _, entry := range info.Settings {
		settings[entry.Key] = entry.Value
	}
	floor := settings["GOAMD64"]
	if settings["GOOS"] != "linux" || settings["GOARCH"] != "amd64" || !x86Level(floor) {
		return "", errors.New("no recognized GOAMD64 baseline for the Linux Bee engine")
	}
	return floor, nil
}

// Inspect the archived engine's requested loader, not the current host's.
// A binary without glibc imports may still require an external interpreter.
func elfInterpreter(engine *elf.File) (string, error) {
	var path string
	for _, header := range engine.Progs {
		if header.Type != elf.PT_INTERP {
			continue
		}
		if path != "" || header.Filesz < 2 || header.Filesz > 4096 {
			return "", errors.New("invalid or duplicate ELF interpreter header")
		}
		raw, err := io.ReadAll(io.LimitReader(header.Open(), int64(header.Filesz)))
		if err != nil {
			return "", fmt.Errorf("read ELF interpreter: %w", err)
		}
		if uint64(len(raw)) != header.Filesz || raw[len(raw)-1] != 0 ||
			bytes.IndexByte(raw[:len(raw)-1], 0) >= 0 || !utf8.Valid(raw) {
			return "", errors.New("invalid ELF interpreter pathname")
		}
		path = string(raw[:len(raw)-1])
	}
	return path, nil
}

func inspectGLIBC(args []string, output io.Writer) (int, error) {
	var platform, arch string
	if len(args) > 0 && args[0] == "--embedded-native" {
		if len(args) < 3 || args[1] != "--target" {
			return 1, fmt.Errorf("E_USAGE: %s", inspectGLIBCUsage)
		}
		selected, linux := strings.CutPrefix(args[2], "linux/")
		if !linux || (selected != "amd64" && selected != "arm64") {
			return 1, fmt.Errorf("E_USAGE: %s", inspectGLIBCUsage)
		}
		platform, arch, args = args[2], selected, args[3:]
	}
	var host string
	var hostVersion glibcVersion
	if len(args) >= 2 && args[0] == "--host-glibc" {
		var ok bool
		host = args[1]
		hostVersion, ok = parseGLIBCVersion(host)
		if !ok {
			return 1, fmt.Errorf("E_USAGE: %s", inspectGLIBCUsage)
		}
		args = args[2:]
	}
	var hostX86 string
	if len(args) >= 2 && args[0] == "--host-x86-level" {
		hostX86, args = args[1], args[2:]
		if !x86Level(hostX86) {
			return 1, fmt.Errorf("E_USAGE: %s", inspectGLIBCUsage)
		}
	}
	if len(args) != 3 || args[0] != "--expect-sha256" || !validHash(strings.ToLower(args[1])) {
		return 1, fmt.Errorf("E_USAGE: %s", inspectGLIBCUsage)
	}
	source, err := stagePinnedHive(args[2], strings.ToLower(args[1]))
	if err != nil {
		return 1, err
	}
	defer os.Remove(source.Name())
	defer source.Close()
	var archive *bundle
	inspect := func(file *os.File) (*bundleManifest, error) {
		native, err := hasNativeHiveTrailer(file)
		if err != nil {
			return nil, err
		}
		if !native {
			// A pure Bee program may still ship a dynamically linked engine.
			return verifiedArchivedExecutable(file)
		}
		archive, err = openNativeSnapshot(file)
		if err != nil {
			return nil, err
		}
		return &archive.manifest, nil
	}
	var manifest *bundleManifest
	executable := source
	if platform == "" {
		manifest, err = inspect(source)
	} else {
		outer, err := openBundleFile(source)
		if err != nil {
			return 1, err
		}
		executable, err = os.CreateTemp("", ".bee-glibc-executable-*")
		if err != nil {
			return 1, err
		}
		defer os.Remove(executable.Name())
		defer executable.Close()
		manifest, err = readNestedSnapshot(outer, executable, platform, "linux", arch, inspect)
		if err != nil {
			return 1, err
		}
	}
	if err != nil {
		return 1, err
	}
	target := &manifest.Targets[0]
	if target.OS != "linux" {
		return 1, errors.New("glibc inspection requires a Linux executable")
	}
	var libraryFiles []bundleFile
	if archive != nil {
		if _, err := archive.validateFiles(target); err != nil {
			return 1, err
		}
		libraryFiles = target.Files
	}
	engine, err := elf.NewFile(executable)
	if err != nil {
		return 1, err
	}
	defer engine.Close()
	entry, floor, err := glibcImports(engine, "@engine")
	if err != nil {
		return 1, err
	}
	interpreter, err := elfInterpreter(engine)
	if err != nil {
		return 1, err
	}
	result := inspectedGLIBC{Target: target.OS + "/" + target.Arch, SymbolFloor: entry.SymbolFloor, Interpreter: interpreter,
		HostGLIBC: host, Objects: []inspectedGLIBCObject{entry}}
	var total int64
	for _, row := range libraryFiles {
		if !strings.HasPrefix(row.Path, "native-libraries/") {
			continue
		}
		if row.Path != "native-libraries/"+row.SHA256+".so" || row.Size <= 0 ||
			row.Size > 128<<20 || total+row.Size > 256<<20 {
			return 1, fmt.Errorf("unsupported native library entry %q", row.Path)
		}
		total += row.Size
		object, v, err := readGLIBCLibrary(archive, row, engine.Machine)
		if err != nil {
			return 1, fmt.Errorf("%s: %w", row.Path, err)
		}
		result.Objects = append(result.Objects, object)
		if object.SymbolFloor != nil && (result.SymbolFloor == nil || slices.Compare(v[:], floor[:]) > 0) {
			floor, result.SymbolFloor = v, object.SymbolFloor
		}
	}
	if archive != nil && len(result.Objects) == 1 {
		return 1, errors.New("no embedded native libraries to inspect")
	}
	code := 0
	if host != "" && result.SymbolFloor != nil {
		below := slices.Compare(hostVersion[:], floor[:]) < 0
		result.BelowFloor = &below
		if below {
			code = 3
		}
	}
	if hostX86 != "" {
		if target.Arch != "amd64" || engine.Machine != elf.EM_X86_64 {
			return 1, errors.New("x86 level inspection requires a Linux amd64 executable")
		}
		required, err := engineGOAMD64(executable)
		if err != nil {
			return 1, err
		}
		below := hostX86 < required
		result.EngineGOAMD64, result.HostX86Level, result.HostBelowEngineGOAMD64 = required, hostX86, &below
		if below {
			code = 3
		}
	}
	if err := json.NewEncoder(output).Encode(result); err != nil {
		return 1, err
	}
	return code, nil
}
