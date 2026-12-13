//go:build bee_toolchain_v2 && !bee_pure_runner

package main

import (
	"bytes"
	"crypto/sha256"
	"encoding/json"
	"fmt"
	"os"
	"strings"
)

// This entry point must not reference the seed's source parser or checker.
// Only the embedded Bee program translates source. The host supplies files,
// the Comb VM and the same linker and package formats as the seed.
// Only linked distributions built with the BIR programs expose these operations.
var birCommand func(*os.File, []string, func() []byte) int
var beeUsage = "bee check [--json] SOURCE | run SOURCE|FILE.hive | build SOURCE [--target comb|native|hive] -o OUTPUT | freeze SOURCE.bee -o NEW.hive | thaw --expect-sha256 HEX INPUT.hive -o NEW.zip | rebuild COMPILER.bee -o OUTPUT | verify [--expect-sha256 HEX] FILE.hive"

type beeCompiler struct {
	capture    func(string) []byte
	program    *program
	diagnostic *beeDiagnostic
	inputs     map[string]bool
}
type beeDiagnostic struct {
	Error string `json:"error"`
	Line  int    `json:"line"`
	File  string `json:"file"`
}

func (c beeCompiler) invoke(source string) []byte {
	var buf bytes.Buffer
	execute(c.program, strings.NewReader(source), &buf)
	raw := buf.Bytes()
	require(len(raw) > 0 && len(raw) <= maxCompactBIR && raw[len(raw)-1] == '\n' && bytes.Count(raw, []byte{'\n'}) == 1, "expected one compact compiler response")
	return raw
}
func (c beeCompiler) translate(file, source string) (*program, []byte) {
	return c.decode(file, source, c.invoke(source))
}
func (c beeCompiler) decode(file, source string, raw []byte) (*program, []byte) {
	var diag beeDiagnostic
	if err := json.Unmarshal(raw, &diag); err != nil {
		fail("E_BIR: invalid compiler output: %v", err)
	}
	if diag.Error != "" {
		require(strings.HasPrefix(diag.Error, "E_") && ident(diag.Error) && diag.Line > 0 && diag.Line <= strings.Count(source, "\n")+1, "invalid compiler diagnostic")
		diag.File = file
		if c.diagnostic != nil {
			*c.diagnostic = diag
		}
		fail("%s: %s:%d", diag.Error, file, diag.Line)
	}
	return compilerProgram(raw), raw
}

func (c beeCompiler) rebuild(exe *os.File, trim int64, source, output string) int {
	// The operator is explicitly choosing to execute this compiler source.
	// Read it once and use the exact same bytes for both passes.
	text := strings.TrimPrefix(string(readFile(source)), "\ufeff")
	if reservedCompilerInput(text) {
		fail("E_SOURCE: invalid compiler source")
	}
	next, raw := c.translate(source, text)
	_, again := (beeCompiler{program: next}).translate(source, text)
	if !bytes.Equal(raw, again) {
		fail("E_TOOLCHAIN: new compiler does not reproduce itself")
	}
	if err := packImage(exe, raw, output, true, toolMagic, trim); err != nil {
		fail("E_IO: %v", err)
	}
	return 0
}

func beeCheckJSON(exe *os.File, args []string, frontend sourceFrontend, diag *beeDiagnostic) (status int) {
	defer func() {
		if v := recover(); v != nil {
			f, ok := v.(fault)
			if !ok {
				panic(v)
			}
			if diag.Error == "" {
				code, _, _ := strings.Cut(f.msg, ":")
				_ = json.NewEncoder(os.Stdout).Encode(map[string]any{"error": code, "message": f.msg})
			} else {
				_ = json.NewEncoder(os.Stdout).Encode(diag)
			}
			status = 1
		}
	}()
	if len(args) == 1 && combPath(args[0]) {
		loadProgram(readFile(args[0]))
	} else {
		buildProject(exe, "check", args, frontend)
	}
	fmt.Println(`{"ok":true}`)
	return 0
}

// The release linker pins the approved compact bytes and exercises the
// compiler before publishing. A manual build without a pin must still
// decompress its compiler before any command, as must appended toolchains.
var releaseCompilerSHA256 string

func linkedCompilerBytes() []byte {
	raw, err := decodeCompact(bytes.NewReader(releaseCompiler), int64(len(releaseCompiler)))
	if err != nil {
		fail("E_TOOLCHAIN: invalid linked compiler: %v", err)
	}
	if len(raw) == 0 {
		fail("E_TOOLCHAIN: invalid linked compiler")
	}
	return raw
}

func compilerInput(exe *os.File) (func() []byte, int64) {
	raw, trim, installed := readToolPayload(exe)
	if !installed {
		if len(releaseCompiler) == 0 {
			fail("E_TOOLCHAIN: install a compiler using bvm toolchain")
		}
		if releaseCompilerSHA256 != "" {
			if fmt.Sprintf("%x", sha256.Sum256(releaseCompiler)) != releaseCompilerSHA256 {
				fail("E_TOOLCHAIN: linked compiler checksum mismatch")
			}
			return linkedCompilerBytes, 0
		}
		raw = linkedCompilerBytes()
	}
	return func() []byte { return raw }, trim
}

func dispatch(exe *os.File) int {
	compilerBytes, trim := compilerInput(exe)
	args := os.Args[1:]
	if len(args) == 0 || args[0] == "--help" {
		fmt.Println(beeUsage)
		return 0
	}
	action, args := args[0], args[1:]
	switch action {
	case "--version":
		fmt.Printf("Bee %s (compiler %x, VM %s)\n", beeCompilerEdition, sha256.Sum256(compilerBytes()), engineVersion)
		return 0
	case "verify":
		if len(args) < 1 || !bundlePath(args[len(args)-1]) {
			fail("E_USAGE: %s", beeUsage)
		}
		allowed, digest, ok := verifyOptions(args[:len(args)-1])
		if !ok {
			fail("E_USAGE: %s", beeUsage)
		}
		if err := inspectBundle(args[len(args)-1], true, false, allowed, digest); err != nil {
			fail("E_BPACK: %v", err)
		}
		return 0
	case "run":
		if len(args) > 0 && bundlePath(args[len(args)-1]) {
			name := args[len(args)-1]
			var comb []byte
			var err error
			if len(args) == 1 {
				comb, err = portableComb(name, true)
			} else {
				_, digest, ok := verifyOptions(args[:len(args)-1])
				if !ok || len(args) != 3 || digest == "" {
					fail("E_USAGE: %s", beeUsage)
				}
				stage, e := stagePinnedHive(name, digest)
				if e != nil {
					fail("E_BPACK: %v", e)
				}
				defer os.Remove(stage.Name())
				defer stage.Close()
				comb, err = portableCombFile(stage, true)
			}
			if err != nil {
				fail("E_BPACK: %v", err)
			}
			execute(loadProgram(comb), os.Stdin, os.Stdout)
			return 0
		}
	case "thaw":
		if len(args) != 5 || args[0] != "--expect-sha256" || args[3] != "-o" {
			fail("E_USAGE: %s", beeUsage)
		}
		export := append([]string{"--with-receipt", "--tree", "rebuild", "--target", "any/any"}, args...)
		if err := checkedFileExport(export, checkRebuild); err != nil {
			fail("E_FREEZE: %v", err)
		}
		return 0
	case "bir":
		if birCommand == nil {
			fail("E_USAGE: %s", beeUsage)
		}
		return birCommand(exe, args, compilerBytes)
	case "freeze", "rebuild", "check", "build":
	default:
		fail("E_USAGE: %s", beeUsage)
	}
	if (action == "run" || action == "check") && len(args) == 1 && combPath(args[0]) {
		p := loadProgram(readFile(args[0]))
		if action == "run" {
			execute(p, os.Stdin, os.Stdout)
		}
		return 0
	}
	var diagnostic beeDiagnostic
	c := beeCompiler{program: compilerProgram(compilerBytes()), diagnostic: &diagnostic, inputs: map[string]bool{}}
	if action == "freeze" {
		return c.freeze(exe, args)
	}
	if action == "rebuild" {
		if len(args) != 3 || args[1] != "-o" || !sourcePath(args[0]) {
			fail("E_USAGE: %s", beeUsage)
		}
		return c.rebuild(exe, trim, args[0], args[2])
	}
	frontend := sourceFrontend{defaultEdition: beeCompilerEdition, compile: c.compile, inputs: c.inputs, trim: trim}
	if action == "check" && len(args) > 0 && args[0] == "--json" {
		return beeCheckJSON(exe, args[1:], frontend, &diagnostic)
	}
	return buildProject(exe, action, args, frontend)
}
