//go:build bee_native_cabi && linux && (amd64 || arm64) && cgo

package main

import (
	"archive/zip"
	"bytes"
	"crypto/sha256"
	"debug/elf"
	"encoding/json"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"regexp"
	"runtime"
	"strconv"
	"strings"
)

var nativeSymbol = regexp.MustCompile(`^[A-Za-z_][A-Za-z0-9_]*$`)

const maxNativePrivate = 12

// GNU ELF assigns value 10 to indirect functions. debug/elf only
// introduced the STT_GNU_IFUNC name in Go 1.23. Keep Go 1.22 builds.
func callableELFSymbol(info byte) bool {
	const gnuIFunc elf.SymType = 10
	kind := elf.ST_TYPE(info)
	return kind == elf.STT_FUNC || kind == gnuIFunc
}

type nativeCallSpec struct {
	hash, symbol, kind string
	deps               []string
}

func nativeCall(e *expr) nativeCallSpec {
	s, ok := e.Value.(string)
	parts := strings.Split(s, ":")
	require(ok && (len(parts) == 3 || len(parts) == 4), "unsupported native C ABI call")
	require(validHash(parts[0]) && nativeSymbol.MatchString(parts[1]), "invalid native C ABI descriptor")
	count := len(e.Operands)
	kind := parts[2]
	bufferShape := count == 2 && e.Type == "Int" &&
		e.Operands[0] != nil && e.Operands[0].Type == "Int" && e.Operands[1] != nil &&
		((kind == "u64_text" && e.Operands[1].Type == "Text") ||
			((kind == "u64_bytes" || kind == "u64_seed_last_bytes") && e.Operands[1].Type == "List[Int]"))
	sizeShape := kind == "size_bytes" && count == 1 && e.Type == "Int" &&
		e.Operands[0] != nil && e.Operands[0].Type == "List[Int]"
	twoByteShape := kind == "i32_two_bytes" && count == 2 && e.Type == "Int" &&
		e.Operands[0] != nil && e.Operands[1] != nil &&
		e.Operands[0].Type == "List[Int]" && e.Operands[1].Type == "List[Int]"
	cStringShape := kind == "i32_cstr" && count == 1 && e.Type == "Int" &&
		e.Operands[0] != nil && e.Operands[0].Type == "Text"
	textResultShape := kind == "text_cstr0" && count == 0 && e.Type == "Text"
	mixedShape := count == 2 && e.Type == "Float" && e.Operands[0] != nil && e.Operands[1] != nil &&
		((kind == "f64_f64_i32" && e.Operands[0].Type == "Float" && e.Operands[1].Type == "Int") ||
			(kind == "f64_i32_f64" && e.Operands[0].Type == "Int" && e.Operands[1].Type == "Float"))
	i64Shape := kind == "i64" && count <= 2 && e.Type == "Int"
	if i64Shape {
		for _, operand := range e.Operands {
			i64Shape = i64Shape && operand != nil && operand.Type == "Int"
		}
	}
	require(bufferShape || sizeShape || twoByteShape || cStringShape || textResultShape || mixedShape || i64Shape || (kind == "u64" && count == 0 && e.Type == "Int") ||
		((count == 1 || count == 2) && ((kind == "i32" && e.Type == "Int") || (kind == "f64" && e.Type == "Float"))),
		"unsupported C ABI signature")
	call := nativeCallSpec{hash: parts[0], symbol: parts[1], kind: kind}
	if len(parts) == 4 {
		call.deps = strings.Split(parts[3], ",")
		require(len(call.deps) <= maxNativePrivate, "too many private native dependencies")
		seen := map[string]bool{call.hash: true}
		for _, dep := range call.deps {
			require(validHash(dep) && !seen[dep], "invalid or duplicate native dependency")
			seen[dep] = true
		}
	}
	return call
}

func checkNativeCall(e *expr) { nativeCall(e) }

type nativeFunction struct {
	Name   string `json:"name"`
	Symbol string `json:"symbol"`
	Type   string `json:"type"`
	Arity  int    `json:"arity"`
}
type nativeDependency struct {
	Library string `json:"library"`
	License string `json:"license"`
}

type nativeProvider struct {
	nativeDependency
	Dependencies       []nativeDependency `json:"dependencies,omitempty"`
	DependencyDir      string             `json:"dependency_dir,omitempty"`
	DependencyLicenses map[string]string  `json:"dependency_licenses,omitempty"`
	Functions          []nativeFunction   `json:"functions"`
	Assets             []nativeAsset      `json:"assets,omitempty"`
}

type nativeELF struct {
	hash, soname string
	needs        []string
	exports      map[string]bool
	provides     map[string]bool
	required     map[string]bool
}

func nativeSystemLibrary(name string) bool {
	switch name {
	case "libc.so.6", "libm.so.6", "libpthread.so.0", "libdl.so.2", "librt.so.1":
		return true
	}
	return (runtime.GOARCH == "amd64" && name == "ld-linux-x86-64.so.2") ||
		(runtime.GOARCH == "arm64" && name == "ld-linux-aarch64.so.1")
}

func readNativeELF(output, directory string, item nativeDependency) (nativeELF, []byte, []byte) {
	for _, name := range []string{item.Library, item.License} {
		if !localBundlePath(name) || filepath.Base(name) != name {
			fail("E_NATIVE_ABI: expected a local library and license filename")
		}
		protectInput(filepath.Join(directory, name), output)
	}
	data := nativeFile(filepath.Join(directory, item.Library))
	license := nativeFile(filepath.Join(directory, item.License))
	check, err := elf.NewFile(bytes.NewReader(data))
	if err != nil {
		fail("E_NATIVE_ABI: expected an ELF shared library: %v", err)
	}
	defer check.Close()
	machine := elf.EM_X86_64
	if runtime.GOARCH == "arm64" {
		machine = elf.EM_AARCH64
	}
	compatible := check.Type == elf.ET_DYN && check.Machine == machine &&
		check.Class == elf.ELFCLASS64 && check.Data == elf.ELFDATA2LSB
	for _, header := range check.Progs {
		if header.Type == elf.PT_INTERP {
			compatible = false
		}
	}
	symbols, symErr := check.DynamicSymbols()
	needed, depErr := check.ImportedLibraries()
	rpath, rpathErr := check.DynString(elf.DT_RPATH)
	runpath, runpathErr := check.DynString(elf.DT_RUNPATH)
	sonames, sonameErr := check.DynString(elf.DT_SONAME)
	if !compatible || symErr != nil || depErr != nil || rpathErr != nil || runpathErr != nil || sonameErr != nil || len(sonames) > 1 {
		fail("E_NATIVE_ABI: expected a Linux %s shared library with exports", runtime.GOARCH)
	}
	if len(rpath)+len(runpath) != 0 {
		fail("E_NATIVE_ABI: library-specific loader paths are not supported")
	}
	x := nativeELF{
		hash: fmt.Sprintf("%x", sha256.Sum256(data)), needs: needed,
		exports: map[string]bool{}, provides: map[string]bool{}, required: map[string]bool{},
	}
	if len(sonames) == 1 {
		x.soname = sonames[0]
	}
	for _, name := range needed {
		if !localBundlePath(name) || filepath.Base(name) != name {
			fail("E_NATIVE_ABI: invalid needed library name %q", name)
		}
	}
	for _, s := range symbols {
		if s.Name == "" {
			continue
		}
		binding := elf.ST_BIND(s.Info)
		if s.Section == elf.SHN_UNDEF {
			if binding == elf.STB_GLOBAL {
				x.required[s.Name] = true
			}
			continue
		}
		if binding != elf.STB_GLOBAL && binding != elf.STB_WEAK {
			continue
		}
		visibility := elf.ST_VISIBILITY(s.Other)
		if visibility != elf.STV_DEFAULT && visibility != elf.STV_PROTECTED {
			continue
		}
		x.provides[s.Name] = true
		if callableELFSymbol(s.Info) {
			x.exports[s.Name] = true
		}
	}
	return x, data, license
}

// Discover only dependencies reachable from the root, using the exact
// needed names under one explicitly supplied directory. The host loader
// search path is never used to locate private input files.
func collectNativeDependencies(output, alias, directory string, config nativeProvider, root nativeELF, files map[string][]byte) map[string]nativeELF {
	dependencies := map[string]nativeELF{}
	licenses := config.DependencyLicenses

	add := func(dir string, item nativeDependency, expected string) nativeELF {
		dep, content, license := readNativeELF(output, dir, item)
		if dep.soname == "" || !localBundlePath(dep.soname) || filepath.Base(dep.soname) != dep.soname ||
			nativeSystemLibrary(dep.soname) || dep.soname == root.soname || dep.hash == root.hash ||
			dependencies[dep.soname].hash != "" || (expected != "" && dep.soname != expected) {
			fail("E_NATIVE_ABI: invalid, reserved, or duplicate dependency SONAME %q", dep.soname)
		}
		files["native-libraries/"+dep.hash+".so"] = content
		files[fmt.Sprintf("licenses/%s-deps/%d.txt", alias, len(dependencies))] = license
		dependencies[dep.soname] = dep
		return dep
	}
	if len(config.Dependencies) > maxNativePrivate || len(licenses) > maxNativePrivate {
		fail("E_NATIVE_ABI: too many private native dependencies")
	}
	if config.DependencyDir == "" {
		if len(licenses) != 0 {
			fail("E_NATIVE_ABI: dependency_licenses requires dependency_dir")
		}
		for _, item := range config.Dependencies {
			add(directory, item, "")
		}
		return dependencies
	}
	if len(config.Dependencies) != 0 || !localBundlePath(config.DependencyDir) || filepath.Base(config.DependencyDir) != config.DependencyDir {
		fail("E_NATIVE_ABI: dependency_dir must name one local directory and cannot be combined with dependencies")
	}
	dir := filepath.Join(directory, config.DependencyDir)
	if info, err := os.Lstat(dir); err != nil || !info.IsDir() {
		fail("E_NATIVE_ABI: dependency_dir must be a regular directory: %s", dir)
	}
	names := append([]string(nil), root.needs...)
	for i := 0; i < len(names); i++ {
		name := names[i]
		if nativeSystemLibrary(name) || dependencies[name].hash != "" {
			continue
		}
		license := licenses[name]
		if license == "" || !localBundlePath(license) || filepath.Base(license) != license {
			fail("E_NATIVE_ABI: declare a local license for private dependency %s", name)
		}
		for _, path := range []string{name, license} {
			info, err := os.Lstat(filepath.Join(dir, path))
			if err != nil || !info.Mode().IsRegular() {
				fail("E_NATIVE_ABI: expected a regular file in dependency_dir: %s", path)
			}
		}
		dep := add(dir, nativeDependency{Library: name, License: license}, name)
		names = append(names, dep.needs...)
	}
	if len(dependencies) != len(licenses) {
		fail("E_NATIVE_ABI: provider contains an unused private dependency license")
	}
	return dependencies
}

func resolveNativeGraph(root nativeELF, dependencies map[string]nativeELF) []string {
	var order []nativeELF
	finished := map[string]bool{}
	visiting := map[string]bool{}
	var visit func(nativeELF)
	visit = func(node nativeELF) {
		if visiting[node.hash] {
			fail("E_NATIVE_ABI: cyclic private native dependency")
		}
		visiting[node.hash] = true
		defer delete(visiting, node.hash)
		for _, name := range node.needs {
			if nativeSystemLibrary(name) || finished[name] {
				continue
			}
			dep, ok := dependencies[name]
			if !ok {
				fail("E_NATIVE_ABI: declare private dependency %s", name)
			}
			visit(dep)
			order = append(order, dep)
			finished[name] = true
		}
	}
	visit(root)
	if len(finished) != len(dependencies) {
		fail("E_NATIVE_ABI: provider contains an unused private dependency")
	}
	// Private dependencies are loaded eagerly before their consumers.
	// An unresolved symbol supplied only by a later library cannot work
	// with that loader. Refuse rather than write an unusable Hive.
	hashes := make([]string, 0, len(order))
	order = append(order, root)
	already := map[string]bool{}
	for i, dep := range order[:len(order)-1] {
		for _, later := range order[i+1:] {
			for _, symbol := range sortedModuleNames(dep.required) {
				if !already[symbol] && later.provides[symbol] {
					fail("E_NATIVE_ABI: private dependency %s references %s from a later-loaded library", dep.soname, symbol)
				}
			}
		}
		for symbol := range dep.provides {
			already[symbol] = true
		}
		hashes = append(hashes, dep.hash)
	}
	return hashes
}

func nativeFile(path string) []byte {
	info, err := os.Stat(path)
	if err != nil {
		fail("E_NATIVE_ABI: %v", err)
	}
	if !info.Mode().IsRegular() || info.Size() > maxNativeInput {
		fail("E_NATIVE_ABI: expected a regular file <=128 MiB: %s", path)
	}
	file, err := os.Open(path)
	if err != nil {
		fail("E_NATIVE_ABI: %v", err)
	}
	defer file.Close()
	data, err := io.ReadAll(io.LimitReader(file, maxNativeInput+1))
	if err != nil {
		fail("E_NATIVE_ABI: %v", err)
	}
	if len(data) > maxNativeInput {
		fail("E_NATIVE_ABI: input exceeded 128 MiB: %s", path)
	}
	return data
}

func nativeFunctions(config nativeProvider, hash string, deps []string, edition string) *program {
	if len(config.Functions) == 0 {
		fail("E_NATIVE_ABI: provider has no functions")
	}
	// New provider fragments pin the consumer's edition. Older serialized
	// fragments retain their historical rules when replayed.
	p := &program{Schema: "bir", Version: 2, Rules: 1, Edition: edition, Statements: []stmt{}}
	seen := map[string]bool{}
	for _, f := range config.Functions {
		if !ident(f.Name) || !nativeSymbol.MatchString(f.Symbol) || seen[f.Name] {
			fail("E_NATIVE_ABI: invalid or duplicate function %q", f.Name)
		}
		typ := "Int"
		switch f.Type {
		case "f64", "i32":
			if f.Arity < 1 || f.Arity > 2 {
				fail("E_NATIVE_ABI: unsupported arity for %s", f.Type)
			}
			if f.Type == "f64" {
				typ = "Float"
			}
		case "f64_f64_i32", "f64_i32_f64":
			if f.Arity != 2 {
				fail("E_NATIVE_ABI: %s requires two arguments", f.Type)
			}
			typ = "Float"
		case "i64":
			if f.Arity < 0 || f.Arity > 2 {
				fail("E_NATIVE_ABI: i64 requires zero, one or two arguments")
			}
		case "u64":
			if f.Arity != 0 {
				fail("E_NATIVE_ABI: u64 requires zero arguments")
			}
		case "u64_text":
			if f.Arity != 2 {
				fail("E_NATIVE_ABI: u64_text requires two arguments, Int and Text")
			}
		case "u64_bytes", "u64_seed_last_bytes":
			if f.Arity != 2 {
				fail("E_NATIVE_ABI: %s requires two arguments, Int and List[Int]", f.Type)
			}
		case "size_bytes":
			if f.Arity != 1 {
				fail("E_NATIVE_ABI: size_bytes requires one List[Int] argument")
			}
		case "i32_two_bytes":
			if f.Arity != 2 {
				fail("E_NATIVE_ABI: i32_two_bytes requires two equal-length List[Int] arguments")
			}
		case "text_cstr0":
			if f.Arity != 0 {
				fail("E_NATIVE_ABI: text_cstr0 requires zero arguments")
			}
			typ = "Text"
		case "i32_cstr":
			if f.Arity != 1 {
				fail("E_NATIVE_ABI: i32_cstr requires one Text argument")
			}
		default:
			fail("E_NATIVE_ABI: unsupported type %q", f.Type)
		}
		seen[f.Name] = true
		params := []field{}
		operands := []*expr{}
		for j := 0; j < f.Arity; j++ {
			n := fmt.Sprintf("a%d", j)
			argType := typ
			if (f.Type == "u64_text" && j == 1) || f.Type == "i32_cstr" {
				argType = "Text"
			} else if ((f.Type == "u64_bytes" || f.Type == "u64_seed_last_bytes") && j == 1) || f.Type == "size_bytes" || f.Type == "i32_two_bytes" {
				argType = "List[Int]"
			} else if (f.Type == "f64_f64_i32" && j == 1) || (f.Type == "f64_i32_f64" && j == 0) {
				argType = "Int"
			}
			params = append(params, field{Name: n, Type: argType})
			operands = append(operands, &expr{Op: "name", Value: n, Type: argType})
		}
		descriptor := hash + ":" + f.Symbol + ":" + f.Type
		if len(deps) != 0 {
			descriptor += ":" + strings.Join(deps, ",")
		}
		body := &expr{Op: "native_cabi_v1", Type: typ, Value: descriptor, Operands: operands}
		p.Statements = append(p.Statements, stmt{Op: "fn", Name: f.Name, Type: typ, Parameters: params, Expression: body})
	}
	checkProgram(p)
	return p
}

func embeddedNativeHive(exe *os.File) bool {
	ok, err := hasNativeHiveTrailer(exe)
	if err != nil {
		fail("E_IO: %v", err)
	}
	return ok
}

// A single-file delivery already contains its engine. Store Comb, not a second executable.
func runEmbeddedNativeHive(exe *os.File, args []string) int {
	if len(args) != 0 {
		fail("E_USAGE: this native Hive does not accept command-line arguments")
	}
	// The archive owns the same descriptor used for the trailer check.
	b, err := openBundleFile(exe)
	if err != nil {
		fail("E_BPACK: %v", err)
	}
	defer b.release()
	target, err := b.selectTarget()
	if err != nil {
		fail("E_BPACK: %v", err)
	}
	if target.OS != runtime.GOOS || target.Arch != runtime.GOARCH || target.Entry != "@bir" {
		fail("E_BPACK: expected a Linux %s native Comb entry", runtime.GOARCH)
	}
	files, err := b.validateFiles(target)
	if err != nil {
		fail("E_BPACK: %v", err)
	}
	entry := files[target.Args[0]]
	if entry.Size > maxNativeInput {
		fail("E_BPACK: native Comb entry exceeds size limit")
	}
	// Comb is used directly from verified memory. Keep the staging tree
	// reserved for payloads that need filesystem paths.
	cacheTarget := *target
	cacheTarget.Files = make([]bundleFile, 0, len(target.Files)-1)
	delete(files, entry.Path)
	for _, f := range target.Files {
		if f.Path != entry.Path {
			cacheTarget.Files = append(cacheTarget.Files, f)
		}
	}
	// Older launchers cached the complete tree, including Comb. Allow
	// both launchers to use the same parent cache without a conflict.
	b.key += "-native-code-v2"
	root, err := b.materialize(&cacheTarget, files)
	if err != nil {
		fail("E_BPACK: %v", err)
	}
	var raw bytes.Buffer
	if err = b.writeBlob(&raw, entry); err != nil {
		fail("E_BPACK: %v", err)
	}

	if err = b.release(); err != nil {
		fail("E_BPACK: %v", err)
	}
	nativeLibraryDir = filepath.Join(root, "native-libraries")
	for path := range files {
		if strings.HasPrefix(path, "native-assets/") {
			if err := os.Setenv("BPACK_ROOT", root); err != nil {
				fail("E_BPACK: %v", err)
			}
			break
		}
	}
	execute(loadProgram(raw.Bytes()), os.Stdin, os.Stdout)
	return 0
}

func writeNativeHive(output, edition string, files map[string][]byte, launcher *os.File, newOnly, compact bool) {
	pending, err := os.CreateTemp(filepath.Dir(output), ".bee-native-hive-*")
	if err != nil {
		fail("E_IO: %v", err)
	}
	defer os.Remove(pending.Name())
	defer pending.Close()
	var offset int64
	if launcher != nil {
		info, err := launcher.Stat()
		if err != nil {
			fail("E_IO: %v", err)
		}
		offset, err = io.Copy(pending, io.NewSectionReader(launcher, 0, info.Size()))
		if err != nil || offset != info.Size() {
			fail("E_IO: could not copy the native launcher")
		}
	}
	z := zip.NewWriter(pending)
	z.SetOffset(offset)
	manifest := bundleManifest{Format: "bpack", Version: 1, Edition: edition,
		ExternalRequirements: []string{"A compatible linux/" + runtime.GOARCH + " system ABI"},
		Targets:              []bundleTarget{{OS: runtime.GOOS, Arch: runtime.GOARCH, Entry: "app", Args: []string{}}}}
	if launcher != nil {
		manifest.Targets[0].Entry = "@bir"
		manifest.Targets[0].Args = []string{"app.comb"}
	}
	seen := map[string]bool{}
	method := uint16(zip.Store)
	if compact {
		method = zip.Deflate
	}
	for _, path := range sortedModuleNames(files) {
		data := files[path]
		digest := fmt.Sprintf("%x", sha256.Sum256(data))
		manifest.Targets[0].Files = append(manifest.Targets[0].Files, bundleFile{
			Path: path, SHA256: digest, Size: int64(len(data)), Executable: path == "app",
		})
		if seen[digest] {
			continue
		}
		seen[digest] = true
		member, err := z.CreateHeader(&zip.FileHeader{Name: "blobs/" + digest, Method: method})
		if err != nil {
			fail("E_IO: %v", err)
		}
		if _, err = member.Write(data); err != nil {
			fail("E_IO: %v", err)
		}
	}
	w, err := z.Create("bpack.json")
	if err != nil {
		fail("E_IO: %v", err)
	}
	if err = json.NewEncoder(w).Encode(manifest); err != nil {
		fail("E_IO: %v", err)
	}
	if err = z.Close(); err != nil {
		fail("E_IO: %v", err)
	}
	if launcher != nil {
		if _, err = io.WriteString(pending, nativeHiveTrailer); err != nil {
			fail("E_IO: %v", err)
		}
		if err = pending.Chmod(0755); err != nil {
			fail("E_IO: %v", err)
		}
	}
	if err = pending.Close(); err != nil {
		fail("E_IO: %v", err)
	}
	if newOnly {
		// Publish only to a new name, even if another writer raced preflight.
		err = os.Link(pending.Name(), output)
	} else {
		err = os.Rename(pending.Name(), output)
	}
	if err != nil {
		fail("E_IO: %v", err)
	}
}

func nativeSourceEdition(edition string) string {
	switch edition {
	case "0.38.0":
		return "0.38"
	case "", "0.38", "0.39-preview":
		return edition
	default:
		fail("E_EDITION: native ABI Hive requires Bee 0.38 or 0.39-preview, not %s", edition)
		return ""
	}
}

func buildNativeHive(exe *os.File, args []string) int {
	const usage = "E_USAGE: bvm build-native-hive SOURCE --provider ALIAS=PROVIDER.json [--provider ...] (--check | -o APP [--self-contained]) [--edition EDITION] [--storage fast-start|compact] [--baseline OLD [--baseline-sha256 HEX]]"
	if len(args) < 1 || !sourcePath(args[0]) {
		fail(usage)
	}
	source := args[0]
	var output, examples, baseline, baselineDigest, edition, storage string
	var selfContained, checkOnly bool
	jobs := 0
	manifests := map[string]string{}
	for i := 1; i < len(args); i++ {
		flag := args[i]
		if flag == "--self-contained" {
			if selfContained {
				fail(usage)
			}
			selfContained = true
			continue
		}
		if flag == "--check" {
			if checkOnly {
				fail(usage)
			}
			checkOnly = true
			continue
		}
		if i+1 == len(args) {
			fail(usage)
		}
		i++
		switch flag {
		case "-o":
			if output != "" || args[i] == "" {
				fail(usage)
			}
			output = args[i]
		case "--storage":
			if storage != "" || (args[i] != "fast-start" && args[i] != "compact") {
				fail("E_USAGE: native Hive storage must be fast-start or compact")
			}
			storage = args[i]
		case "--edition":
			if edition != "" || args[i] == "" {
				fail(usage)
			}
			edition = args[i]
		case "--examples":
			if examples != "" || args[i] == "" {
				fail(usage)
			}
			examples = args[i]
		case "--baseline":
			if baseline != "" || args[i] == "" {
				fail(usage)
			}
			baseline = args[i]
		case "--baseline-sha256":
			digest := strings.ToLower(args[i])
			if baselineDigest != "" || !validHash(digest) {
				fail("E_USAGE: --baseline-sha256 requires one SHA-256 digest")
			}
			baselineDigest = digest
		case "--example-jobs":
			n, err := strconv.Atoi(args[i])
			if err != nil || n < 1 || n > 8 || jobs != 0 {
				fail("E_USAGE: --example-jobs must be an integer from 1 to 8")
			}
			jobs = n
		case "--provider":
			alias, path, ok := strings.Cut(args[i], "=")
			if !ok || !ident(alias) || path == "" || manifests[alias] != "" {
				fail(usage)
			}
			manifests[alias] = path
		default:
			fail(usage)
		}
	}
	if len(manifests) == 0 || (checkOnly && (output != "" || selfContained || storage != "")) ||
		(!checkOnly && (output == "" || (!selfContained && filepath.Ext(output) != ".hive"))) {
		fail(usage)
	}
	if baseline == "" && baselineDigest != "" {
		fail("E_USAGE: --baseline-sha256 requires --baseline")
	}
	if baseline != "" && examples != "" {
		fail("E_NATIVE_BASELINE: a replacement must use the sealed examples, not --examples")
	}
	if jobs == 0 {
		jobs = 1
	} else if examples == "" && baseline == "" {
		fail("E_USAGE: --example-jobs requires native examples or a baseline")
	}
	var installed string
	if !checkOnly {
		installed = engineInstallPath(exe)
	}
	refuseForeignLock(source)
	project, projectRoot := projectFor(source, true)
	pinned := nativeSourceEdition(project.Language.Edition)
	edition = nativeSourceEdition(edition)
	if edition == "" {
		edition = pinned
	} else if pinned != "" && pinned != edition {
		fail("E_EDITION: native build requests %s but project pins %s", edition, pinned)
	}
	if edition == "" {
		edition = "0.38"
	}
	if len(project.Libraries) != 0 || len(project.Bindings) != 0 || len(project.adapterPaths) != 0 || project.Compatibility.Examples != "" {
		fail("E_API_CONTRACT: native ABI Hive does not yet support project library bindings, adapters or compatibility examples")
	}
	protectInput(filepath.Join(projectRoot, "b.toml"), output)
	protectInput(source, output)
	protectEngineOutput(exe, installed, output)
	sourceBytes := readFile(source)
	var contract nativeContract
	label := examples
	if baseline != "" {
		if !checkOnly {
			if _, err := os.Lstat(output); !os.IsNotExist(err) {
				fail("E_OUTPUT: a native replacement requires a new output path")
			}
		}
		contract = nativeBaseline(baseline, baselineDigest, edition)
		label = baseline + ":" + nativeContractPath
	} else if examples != "" {
		protectInput(examples, output)
		contract = nativeContract{Examples: readNativeExamples(examples)}
	}
	packages := map[string]*program{}
	files := map[string][]byte{}
	var assetBudget nativeAssetBudget
	for _, alias := range sortedModuleNames(manifests) {
		path := manifests[alias]
		protectInput(path, output)
		var config nativeProvider
		decoder := json.NewDecoder(bytes.NewReader(nativeFile(path)))
		decoder.DisallowUnknownFields()
		if err := decoder.Decode(&config); err != nil {
			fail("E_NATIVE_ABI: %v", err)
		}
		if decoder.Decode(new(any)) != io.EOF {
			fail("E_NATIVE_ABI: unexpected data after provider manifest")
		}
		directory := filepath.Dir(path)
		captureNativeAssets(output, directory, alias, config.Assets, files, &assetBudget)
		root, data, license := readNativeELF(output, directory, config.nativeDependency)
		files["native-libraries/"+root.hash+".so"] = data
		files["licenses/"+alias+".txt"] = license
		dependencies := collectNativeDependencies(output, alias, directory, config, root, files)
		order := resolveNativeGraph(root, dependencies)
		for _, f := range config.Functions {
			if !root.exports[f.Symbol] {
				fail("E_NATIVE_ABI: shared library does not export %s", f.Symbol)
			}
		}
		packages[alias] = nativeFunctions(config, root.hash, order, edition)
	}
	imports := map[string][]byte{}
	readImport := func(path string) ([]byte, error) {
		protectInput(path, output)
		if data, ok := imports[path]; ok {
			return data, nil
		}
		data, err := os.ReadFile(path)
		if err == nil && label != "" {
			imports[path] = data
		}
		return data, err
	}
	p, links := compileSourceWithImports(source, string(sourceBytes), edition, packages, readImport)
	attach(p, packages, links)
	if label != "" {
		digest := nativeApplicationHash(source, sourceBytes, imports)
		if baseline != "" && contract.ApplicationSHA256 != digest {
			fail("E_NATIVE_BASELINE: application source differs from the accepted build")
		}
		contract.ApplicationSHA256 = digest
		verifyNativeExamples(exe, label, contract.Examples, packages, files, jobs)
	}
	if checkOnly {
		return 0
	}
	if label != "" {
		raw, err := json.Marshal(contract)
		if err != nil {
			fail("E_NATIVE_BASELINE: %v", err)
		}
		files[nativeContractPath] = raw
	}
	raw, err := json.Marshal(p)
	if err != nil {
		fail("E_BIR: %v", err)
	}
	// A new engine may have been installed while provider checks ran.
	protectEngineOutput(exe, installed, output)
	if selfContained {
		files["app.comb"] = raw
		writeNativeHive(output, edition, files, exe, baseline != "", storage == "compact")
		return 0
	}
	stage, err := os.MkdirTemp("", "bee-native-hive-")
	if err != nil {
		fail("E_IO: %v", err)
	}
	defer os.RemoveAll(stage)
	embeddedApp := filepath.Join(stage, "app")
	if err = pack(exe, raw, embeddedApp); err != nil {
		fail("E_NATIVE_ABI: %v", err)
	}
	files["app"] = nativeFile(embeddedApp)
	writeNativeHive(output, edition, files, nil, baseline != "", storage == "compact")
	return 0
}
