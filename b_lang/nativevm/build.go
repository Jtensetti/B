package main

import (
	"bytes"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"slices"
	"sort"
	"strconv"
	"strings"

	"github.com/BurntSushi/toml"
)

const currentSourceEdition = "0.37" // Keep the historical default for unmarked standalone source.

type sourceProject struct {
	Language      struct{ Edition string }
	Libraries     map[string]string
	Bindings      map[string]string
	Adapters      toml.Primitive
	adapterPaths  map[string]string
	Compatibility struct{ Examples string }
}

func sortedModuleNames[T any](entries map[string]T) []string {
	keys := make([]string, 0, len(entries))
	for k := range entries {
		keys = append(keys, k)
	}
	sort.Strings(keys)
	return keys
}
func projectLocation(file string) (string, string) {
	full, err := filepath.Abs(file)
	if err != nil {
		fail("E_IO: %v", err)
	}
	for dir := filepath.Dir(full); ; dir = filepath.Dir(dir) {
		name := filepath.Join(dir, "b.toml")
		if _, err := os.Stat(name); err == nil {
			return name, dir
		} else if !os.IsNotExist(err) {
			fail("E_IO: %v", err)
		}
		if filepath.Dir(dir) == dir {
			break
		}
	}
	return "", filepath.Dir(full)
}

func projectFor(file string, loadAdapters bool) (sourceProject, string) {
	return readProject(file, loadAdapters, readFile)
}

func readProject(file string, loadAdapters bool, read func(string) []byte) (sourceProject, string) {
	name, dir := projectLocation(file)
	var p sourceProject
	if name != "" {
		meta, err := toml.Decode(string(read(name)), &p)
		if err != nil {
			fail("E_EDITION: %v", err)
		}
		if loadAdapters && meta.IsDefined("adapters") {
			if err := meta.PrimitiveDecode(p.Adapters, &p.adapterPaths); err != nil {
				fail("E_LIBRARY: %v", err)
			}
		}
	}
	return p, dir
}
func editionMinor(edition string) int {
	_, rest, _ := strings.Cut(edition, ".")
	minor, _, _ := strings.Cut(rest, ".")
	minor, _, _ = strings.Cut(minor, "-")
	v, _ := strconv.Atoi(minor)
	return v
}
func writeProduct(path string, raw []byte) {
	if path == "" {
		if _, err := os.Stdout.Write(raw); err != nil {
			fail("E_IO: %v", err)
		}
		return
	}
	f, err := os.CreateTemp(filepath.Dir(path), ".b-build-*")
	if err != nil {
		fail("E_IO: %v", err)
	}
	defer os.Remove(f.Name())
	defer f.Close()
	if _, err = f.Write(raw); err != nil {
		fail("E_IO: %v", err)
	}
	if err = f.Close(); err != nil {
		fail("E_IO: %v", err)
	}
	if err = os.Rename(f.Name(), path); err != nil {
		fail("E_IO: %v", err)
	}
}

// Capture the installed name before consuming any build inputs. Linux
// reads the running image through procfs, which continues to refer to the
// old inode after an upgrade. Neither version can be a build destination.
func engineInstallPath(exe *os.File) string {
	if exe.Name() != "/proc/self/exe" {
		return exe.Name()
	}
	name, err := os.Executable()
	if err != nil {
		fail("E_IO: %v", err)
	}
	return name
}

func protectEngineOutput(exe *os.File, installed, output string) {
	protectInput(exe.Name(), output)
	if output != "" && installed != exe.Name() {
		// Also reserve the install location during a gap between renames.
		if path, err := filepath.Abs(output); err == nil && path == installed {
			fail("E_OUTPUT: output would overwrite input %s", installed)
		}
		protectInput(installed, output)
	}
}

func protectInput(input, output string) {
	if output == "" {
		return
	}
	a, err := os.Stat(input)
	b, other := os.Stat(output)
	if err == nil && other == nil && os.SameFile(a, b) {
		fail("E_OUTPUT: output would overwrite input %s", input)
	}
}
func assignment(s string) (string, string) {
	k, v, ok := strings.Cut(s, "=")
	if !ok || k == "" || v == "" {
		fail("E_USAGE: expected NAME=VALUE, got %q", s)
	}
	return k, v
}

// Only the hosted compiler can replay v1 locks against foreign providers.
func refuseForeignLock(file string) {
	lock := file + ".api-lock.json"
	if _, err := os.Lstat(lock); err == nil {
		fail("E_API_CONTRACT: %s requires the host verifier; seal with b build --target bpack", lock)
	} else if !os.IsNotExist(err) {
		fail("E_IO: %v", err)
	}
}

// An adapter is compiled as a new self-contained B module under the current
// edition. Its only dependency is the provider under the private name upstream.
// The client retains its own original edition, bindings and consumer examples.
func applyPackageAdapters(adapters map[string]string, libs map[string]*program, root, output string) {
	if len(adapters) == 0 {
		return
	}
	isolated, err := os.MkdirTemp("", "b-adapter-src-*")
	if err != nil {
		fail("E_IO: %v", err)
	}
	defer os.RemoveAll(isolated)
	for _, alias := range sortedModuleNames(adapters) {
		if libs[alias] == nil {
			fail("E_LIBRARY: adapter supplied for unknown library %s", alias)
		}
		file := adapters[alias]
		if !filepath.IsAbs(file) {
			file = filepath.Join(root, file)
		}
		refuseForeignLock(file)
		protectInput(file, output)
		upstream := map[string]*program{"upstream": libs[alias]}
		p, bindings := compileSource(filepath.Join(isolated, filepath.Base(file)), string(readFile(file)), currentSourceEdition, upstream)
		attach(p, upstream, bindings)
		libs[alias] = p
	}
}

type sourceFrontend struct {
	// When set, consume the canonical Comb in memory, before any execution or output file.
	inspect func([]byte)
	read    func(string) []byte
	freeze  func([]byte) error

	inputs         map[string]bool
	defaultEdition string
	compile        func(string, string, string, map[string]*program) (*program, map[string]string)
	adapters       func(map[string]string, map[string]*program, string, string)
	trim           int64
}

func nativeBuild(exe *os.File, action string, args []string) int {
	inputs := map[string]bool{}
	compile := func(file, source, edition string, libs map[string]*program) (*program, map[string]string) {
		return compileWithReader(file, source, edition, libs, func(path string) ([]byte, error) {
			inputs[path] = true
			return os.ReadFile(path)
		}, false)
	}
	return buildProject(exe, action, args, sourceFrontend{defaultEdition: currentSourceEdition, compile: compile, adapters: applyPackageAdapters, inputs: inputs})
}

func buildProject(exe *os.File, action string, args []string, frontend sourceFrontend) int {
	if len(args) == 0 {
		fail("E_USAGE: %s requires an input file", action)
	}
	var installed string
	if action == "build" {
		installed = engineInstallPath(exe)
	}
	var file, edition, output, examples string
	var runnerPath, runnerDigest string
	var requirements []string
	selfContained := false
	target := "native"
	paths := map[string]string{}
	links := map[string]string{}
	for i := 0; i < len(args); i++ {
		arg := args[i]
		key, val, inline := strings.Cut(arg, "=")
		switch key {
		case "--runner-sha256":
			if inline || i+2 >= len(args) || runnerPath != "" || args[i+2] == "" || strings.HasPrefix(args[i+2], "-") {
				fail("E_USAGE: use --runner-sha256 HEX RUNNER once")
			}
			runnerDigest, runnerPath = args[i+1], args[i+2]
			i += 2
		case "--self-contained":
			if inline {
				fail("E_USAGE: --self-contained takes no value")
			}
			selfContained = true
		case "-o", "--output", "--frontend", "--edition", "--target", "--library", "--bind", "--examples", "--requires":
			if !inline {
				i++
				if i >= len(args) {
					fail("E_USAGE: %s needs a value", key)
				}
				val = args[i]
			}
			switch key {
			case "-o", "--output":
				output = val
			case "--frontend":
				if frontend.adapters != nil || val != "bee" {
					fail("E_USAGE: use the standalone bee executable for --frontend bee")
				}
			case "--edition":
				edition = val
			case "--examples":
				examples = val
			case "--requires":
				if strings.TrimSpace(val) == "" {
					fail("E_USAGE: --requires needs a non-empty external requirement")
				}
				requirements = append(requirements, val)
			case "--target":
				target = val
			case "--library":
				k, v := assignment(val)
				if !ident(k) || paths[k] != "" {
					fail("E_USAGE: invalid or duplicate module %s", k)
				}
				paths[k] = v
			case "--bind":
				k, v := assignment(val)
				if links[k] != "" {
					fail("E_USAGE: duplicate binding %s", k)
				}
				links[k] = v
			}
		default:
			if strings.HasPrefix(arg, "-") || file != "" {
				fail("E_USAGE: unexpected argument %q", arg)
			}
			file = arg
		}
	}
	if file == "" {
		fail("E_USAGE: missing input")
	}
	if target == "comb" {
		target = "bir"
	}
	if target != "bir" && target != "native" && target != "bpack" && target != "hive" {
		fail("E_USAGE: expected target comb, native, hive, bir or bpack")
	}
	sealed := action == "build" && (target == "bpack" || target == "hive")
	if selfContained && (action != "build" || target != "hive" || len(requirements) != 0) {
		fail("E_USAGE: --self-contained requires --target hive without external requirements")
	}
	if len(requirements) > 0 && !sealed {
		fail("E_USAGE: --requires is a Hive build option")
	}
	if sealed {
		refuseForeignLock(file)
		if output == "" && !selfContained {
			output = strings.TrimSuffix(file, filepath.Ext(file)) + "." + target
		}
	}
	var runner *os.File
	if runnerPath != "" {
		if action != "build" || (target != "native" && !selfContained) || output == "" {
			fail("E_USAGE: --runner-sha256 requires a native or self-contained Hive build with -o")
		}
		var err error
		runner, err = stagePureRunner(runnerPath, runnerDigest)
		if err != nil {
			fail("E_BPACK: %v", err)
		}
		defer os.Remove(runner.Name())
		defer runner.Close()
	}
	read := frontend.read
	if read == nil {
		read = readFile
	}
	manifest, root := readProject(file, sealed || frontend.freeze != nil, read)
	if frontend.freeze != nil {
		for _, v := range manifest.Libraries {
			if filepath.IsAbs(v) || !combPath(v) {
				fail("E_FREEZE: libraries must use relative Comb paths")
			}
		}
		if v := manifest.Compatibility.Examples; v != "" && (filepath.IsAbs(v) || filepath.Ext(v) != ".json") {
			fail("E_FREEZE: examples must use a relative JSON path")
		}
	}
	if edition == "" {
		edition = manifest.Language.Edition
	}
	if edition == "" {
		// The standalone 0.37 frontend already used its own arithmetic for
		// unmarked source. Record those rules explicitly in new artifacts.
		edition = frontend.defaultEdition
	}
	if strings.Count(edition, ".") == 2 {
		edition = strings.TrimSuffix(edition, ".0")
	}
	if frontend.adapters == nil && edition != frontend.defaultEdition {
		fail("E_EDITION: Bee compiler requires %s, got %s", frontend.defaultEdition, edition)
	}
	if _, ok := sourceProfiles()[edition]; !ok {
		fail("E_EDITION: unknown source edition %s", edition)
	}
	for k, v := range manifest.Libraries {
		if _, set := paths[k]; !set {
			if !filepath.IsAbs(v) {
				v = filepath.Join(root, v)
			}
			paths[k] = v
		}
	}
	for k, v := range manifest.Bindings {
		if _, set := links[k]; !set {
			links[k] = v
		}
	}
	libs := map[string]*program{}
	for _, k := range sortedModuleNames(paths) {
		if !ident(k) {
			fail("E_LIBRARY: invalid module name %s", k)
		}
		libs[k] = loadProgram(read(paths[k]))
	}
	if (sealed || frontend.freeze != nil) && len(manifest.adapterPaths) > 0 {
		if frontend.adapters == nil {
			fail("E_LIBRARY: package adapters require the seed frontend")
		}
		frontend.adapters(manifest.adapterPaths, libs, root, output)
	}
	var p *program
	if combPath(file) {
		p = loadProgram(read(file))
	} else {
		var imports map[string]string
		p, imports = frontend.compile(file, string(read(file)), edition, libs)
		for k, v := range imports {
			if _, set := links[k]; !set {
				links[k] = v
			}
		}
	}
	attach(p, libs, links)
	if examples == "" && manifest.Compatibility.Examples != "" {
		examples = manifest.Compatibility.Examples
		if !filepath.IsAbs(examples) {
			examples = filepath.Join(root, examples)
		}
	}
	if examples != "" {
		var compact bytes.Buffer
		if err := json.Compact(&compact, read(examples)); err != nil {
			fail("E_API_CONTRACT: %v", err)
		}
		cases := compact.Bytes()
		if !slices.ContainsFunc(p.ConsumerExamples, func(old json.RawMessage) bool { return bytes.Equal(old, cases) }) {
			p.ConsumerExamples = append(p.ConsumerExamples, cases)
		}
	}

	for _, cases := range p.ConsumerExamples {
		checkProviderCases(cases, p.Modules)
	}
	raw, err := json.Marshal(p)
	if err != nil {
		fail("E_BIR: %v", err)
	}
	raw = append(raw, '\n')
	checked := loadProgram(raw)
	if frontend.inspect != nil {
		frontend.inspect(raw)
		return 0
	}
	if frontend.freeze != nil {
		if usesNativeProvider(checked) || len(raw) > maxCompactBIR || checked.Edition != beeCompilerEdition {
			fail("E_FREEZE: expected portable Preview Comb")
		}
		if err := frontend.freeze(raw); err != nil {
			fail("E_FREEZE: %v", err)
		}
		return 0
	}
	if action == "check" {
		return 0
	}
	if action == "run" {
		execute(checked, os.Stdin, os.Stdout)
		return 0
	}
	if (target == "native" || selfContained) && output == "" {
		output = strings.TrimSuffix(file, filepath.Ext(file))
		if filepath.Ext(installed) == ".exe" {
			output += ".exe"
		}
	}
	protectInput(file, output)
	protectInput(file+".api-lock.json", output)
	for path := range frontend.inputs {
		protectInput(path, output)
		protectInput(path+".api-lock.json", output)
	}
	protectInput(filepath.Join(root, "b.toml"), output)
	protectInput(examples, output)
	protectEngineOutput(exe, installed, output)
	for _, v := range paths {
		protectInput(v, output)
	}
	if selfContained && (p.Edition == "" || len(raw) > maxCompactBIR) {
		fail("E_BPACK: only compact pure Bee Hive archives can be packed as native executables")
	}
	if sealed && !selfContained {
		rules := p.Edition
		if rules == "" {
			rules = edition
		}
		raw, err = pureBundle(raw, rules, p.Edition != "", requirements)
		if err != nil {
			fail("E_BPACK: %v", err)
		}
	}
	if runner != nil {
		if checked.Edition == "" || usesNativeProvider(checked) || len(raw) > maxCompactBIR {
			fail("E_BPACK: a pure runner needs a marked, compact program without native dependencies")
		}
		if err := packWithOutputMode(runner, raw, output, true); err != nil {
			fail("E_IO: %v", err)
		}
		return 0
	}
	if target == "native" || selfContained {
		if err := packImage(exe, raw, output, false, magic, frontend.trim); err != nil {
			fail("E_IO: %v", err)
		}
	} else {
		writeProduct(output, raw)
	}
	return 0
}
func combPath(path string) bool {
	ext := strings.ToLower(filepath.Ext(path))
	return ext == ".bir" || ext == ".comb"
}
func sourcePath(path string) bool {
	switch strings.ToLower(filepath.Ext(path)) {
	case ".bee", ".b", ".b4", ".bsrc":
		return true
	}
	return false
}
func bundlePath(file string) bool {
	switch strings.ToLower(filepath.Ext(file)) {
	case ".bpack", ".hive":
		return true
	}
	return false
}

func nativeUsage() {
	fmt.Fprintln(os.Stderr, "usage: bvm build SOURCE --target native|comb|hive|bir|bpack [-o FILE] [--edition EDITION] [--requires REQUIREMENT | --self-contained] [--library NAME=LIB.bir] [--bind NAME=MODULE.FUNCTION]\n       bvm run SOURCE | bvm PROGRAM.hive | bvm PROGRAM.comb | bvm check PROGRAM.comb | bvm pack PROGRAM.comb|PURE.hive EXECUTABLE\n       "+verifyHiveUsage+"\n       "+recoverHiveUsage+"\n       "+pinnedHiveUsage+"\n       "+sliceHiveUsage)
}
