//go:build bee_native_cabi && linux && amd64 && cgo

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
	"strings"
)

const maxNativeInput = 128 << 20

var nativeSymbol = regexp.MustCompile(`^[A-Za-z_][A-Za-z0-9_]*$`)

type nativeCallSpec struct{ hash, symbol, kind string }

func nativeCall(e *expr) nativeCallSpec {
	s, ok := e.Value.(string)
	parts := strings.Split(s, ":")
	require(ok && len(parts) == 3, "unsupported native C ABI call")
	require(validHash(parts[0]) && nativeSymbol.MatchString(parts[1]), "invalid native C ABI descriptor")
	count := len(e.Operands)
	kind := parts[2]
	require((kind == "u64" && count == 0 && e.Type == "Int") ||
		((count == 1 || count == 2) && ((kind == "i32" && e.Type == "Int") || (kind == "f64" && e.Type == "Float"))),
		"unsupported C ABI signature")
	return nativeCallSpec{parts[0], parts[1], parts[2]}
}

func checkNativeCall(e *expr) { nativeCall(e) }

type nativeFunction struct {
	Name   string `json:"name"`
	Symbol string `json:"symbol"`
	Type   string `json:"type"`
	Arity  int    `json:"arity"`
}
type nativeProvider struct {
	Library   string           `json:"library"`
	License   string           `json:"license"`
	Functions []nativeFunction `json:"functions"`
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

func nativeFunctions(config nativeProvider, hash string) *program {
	if len(config.Functions) == 0 {
		fail("E_NATIVE_ABI: provider has no functions")
	}
	p := &program{Schema: "bir", Version: 2, Rules: 1, Edition: "0.38", Statements: []stmt{}}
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
		case "u64":
			if f.Arity != 0 {
				fail("E_NATIVE_ABI: u64 requires zero arguments")
			}
		default:
			fail("E_NATIVE_ABI: unsupported type %q", f.Type)
		}
		seen[f.Name] = true
		params := []field{}
		operands := []*expr{}
		for j := 0; j < f.Arity; j++ {
			n := fmt.Sprintf("a%d", j)
			params = append(params, field{Name: n, Type: typ})
			operands = append(operands, &expr{Op: "name", Value: n, Type: typ})
		}
		body := &expr{Op: "native_cabi_v1", Type: typ, Value: hash + ":" + f.Symbol + ":" + f.Type, Operands: operands}
		p.Statements = append(p.Statements, stmt{Op: "fn", Name: f.Name, Type: typ, Parameters: params, Expression: body})
	}
	checkProgram(p)
	return p
}

func writeNativeHive(output string, files map[string][]byte) {
	pending, err := os.CreateTemp(filepath.Dir(output), ".bee-native-hive-*")
	if err != nil {
		fail("E_IO: %v", err)
	}
	defer os.Remove(pending.Name())
	defer pending.Close()
	z := zip.NewWriter(pending)
	manifest := bundleManifest{Format: "bpack", Version: 1, Edition: "0.38",
		ExternalRequirements: []string{"A compatible linux/amd64 system ABI"},
		Targets:              []bundleTarget{{OS: "linux", Arch: "amd64", Entry: "app", Args: []string{}}}}
	seen := map[string]bool{}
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
		member, err := z.CreateHeader(&zip.FileHeader{Name: "blobs/" + digest, Method: zip.Store})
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
	if err = pending.Close(); err != nil {
		fail("E_IO: %v", err)
	}
	if err = os.Rename(pending.Name(), output); err != nil {
		fail("E_IO: %v", err)
	}
}

func buildNativeHive(exe *os.File, args []string) int {
	const usage = "E_USAGE: bvm build-native-hive SOURCE -o APP.hive --provider ALIAS=PROVIDER.json [--provider ...]"
	if len(args) < 5 || !sourcePath(args[0]) {
		fail(usage)
	}
	source := args[0]
	var output string
	manifests := map[string]string{}
	for i := 1; i+1 < len(args); i += 2 {
		switch args[i] {
		case "-o":
			if output != "" || filepath.Ext(args[i+1]) != ".hive" {
				fail(usage)
			}
			output = args[i+1]
		case "--provider":
			alias, path, ok := strings.Cut(args[i+1], "=")
			if !ok || !ident(alias) || path == "" || manifests[alias] != "" {
				fail(usage)
			}
			manifests[alias] = path
		default:
			fail(usage)
		}
	}
	if len(args)%2 == 0 || output == "" || len(manifests) == 0 {
		fail(usage)
	}
	refuseForeignLock(source)
	project, projectRoot := projectFor(source, true)
	if edition := project.Language.Edition; edition != "" && edition != "0.38" && edition != "0.38.0" {
		fail("E_EDITION: native ABI Hive requires Bee 0.38; project pins %s", edition)
	}
	if len(project.Libraries) != 0 || len(project.Bindings) != 0 || len(project.adapterPaths) != 0 || project.Compatibility.Examples != "" {
		fail("E_API_CONTRACT: native ABI Hive does not yet support project library bindings, adapters or compatibility examples")
	}
	protectInput(filepath.Join(projectRoot, "b.toml"), output)
	protectInput(source, output)
	protectInput(exe.Name(), output)
	packages := map[string]*program{}
	files := map[string][]byte{}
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
		for _, name := range []string{config.Library, config.License} {
			if !localBundlePath(name) || filepath.Base(name) != name {
				fail("E_NATIVE_ABI: expected a local library and license filename")
			}
			protectInput(filepath.Join(filepath.Dir(path), name), output)
		}
		library := filepath.Join(filepath.Dir(path), config.Library)
		data := nativeFile(library)
		check, err := elf.NewFile(bytes.NewReader(data))
		if err != nil {
			fail("E_NATIVE_ABI: expected an ELF shared library: %v", err)
		}
		compatible := check.Type == elf.ET_DYN && check.Machine == elf.EM_X86_64 && check.Class == elf.ELFCLASS64
		for _, header := range check.Progs {
			if header.Type == elf.PT_INTERP {
				compatible = false
			}
		}
		symbols, err := check.DynamicSymbols()
		needed, depErr := check.ImportedLibraries()
		rpath, rpathErr := check.DynString(elf.DT_RPATH)
		runpath, runpathErr := check.DynString(elf.DT_RUNPATH)
		check.Close()
		if !compatible || err != nil || depErr != nil || rpathErr != nil || runpathErr != nil {
			fail("E_NATIVE_ABI: expected a Linux x86-64 shared library with exports")
		}
		if len(rpath)+len(runpath) != 0 {
			fail("E_NATIVE_ABI: library-specific loader paths are not supported")
		}
		for _, dependency := range needed {
			switch dependency {
			case "libc.so.6", "libm.so.6", "libpthread.so.0", "libdl.so.2", "librt.so.1", "ld-linux-x86-64.so.2":
			default:
				fail("E_NATIVE_ABI: private dependency %s is not supported", dependency)
			}
		}
		exports := map[string]bool{}
		for _, s := range symbols {
			if s.Section != elf.SHN_UNDEF && (elf.ST_TYPE(s.Info) == elf.STT_FUNC || elf.ST_TYPE(s.Info) == elf.STT_GNU_IFUNC) {
				exports[s.Name] = true
			}
		}
		for _, f := range config.Functions {
			if !exports[f.Symbol] {
				fail("E_NATIVE_ABI: shared library does not export %s", f.Symbol)
			}
		}
		digest := fmt.Sprintf("%x", sha256.Sum256(data))
		files["native-libraries/"+digest+".so"] = data
		files["licenses/"+alias+".txt"] = nativeFile(filepath.Join(filepath.Dir(path), config.License))
		packages[alias] = nativeFunctions(config, digest)
	}
	p, links := compileSource(source, string(readFile(source)), "0.38", packages)
	attach(p, packages, links)
	raw, err := json.Marshal(p)
	if err != nil {
		fail("E_BIR: %v", err)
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
	writeNativeHive(output, files)
	return 0
}
