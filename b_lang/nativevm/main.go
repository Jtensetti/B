package main

import (
	"bytes"
	"crypto/sha256"
	"encoding/binary"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"strings"
)

const engineVersion = "1.1"
const magic = "BIRAPP01"
const footerSize = 8 + sha256.Size + len(magic)

func embedded(exe *os.File) ([]byte, bool) {
	info, err := exe.Stat()
	if err != nil {
		fail("E_IO: %v", err)
	}
	size := info.Size()
	if size < int64(footerSize) {
		return nil, false
	}
	footer := make([]byte, footerSize)
	if _, err = exe.ReadAt(footer, size-int64(footerSize)); err != nil {
		fail("E_IO: %v", err)
	}
	if string(footer[8+sha256.Size:]) != magic {
		return nil, false
	}
	n := binary.LittleEndian.Uint64(footer)
	require(n > 0 && n <= uint64(size-int64(footerSize)), "invalid embedded program length")
	raw := make([]byte, n)
	if _, err = exe.ReadAt(raw, size-int64(footerSize)-int64(n)); err != nil {
		fail("E_IO: %v", err)
	}
	sum := sha256.Sum256(raw)
	require(bytes.Equal(sum[:], footer[8:8+sha256.Size]), "embedded program checksum mismatch")
	return raw, true
}
func pack(exe *os.File, raw []byte, path string) error {
	// Finish validation before touching the destination. Never overwrite the engine itself.
	loadProgram(raw)
	if target, err := os.Stat(path); err == nil {
		src, err := exe.Stat()
		if err != nil {
			return err
		}
		if os.SameFile(src, target) {
			return errors.New("output would overwrite the B engine")
		}
	}
	f, err := os.CreateTemp(filepath.Dir(path), ".b-native-*")
	if err != nil {
		return err
	}
	defer os.Remove(f.Name())
	defer f.Close()
	if _, err = exe.Seek(0, io.SeekStart); err != nil {
		return err
	}
	if _, err = io.Copy(f, exe); err != nil {
		return err
	}
	if _, err = f.Write(raw); err != nil {
		return err
	}
	var footer [footerSize]byte
	binary.LittleEndian.PutUint64(footer[:], uint64(len(raw)))
	sum := sha256.Sum256(raw)
	copy(footer[8:], sum[:])
	copy(footer[8+sha256.Size:], magic)
	if _, err = f.Write(footer[:]); err != nil {
		return err
	}
	if err = f.Chmod(0755); err != nil {
		return err
	}
	if err = f.Close(); err != nil {
		return err
	}
	return os.Rename(f.Name(), path)
}
func readFile(path string) []byte {
	raw, err := os.ReadFile(path)
	if err != nil {
		fail("E_IO: %v", err)
	}
	return raw
}
func run() (status int) {
	defer func() {
		if problem := recover(); problem != nil {
			if err, ok := problem.(fault); ok {
				fmt.Fprintln(os.Stderr, err.msg)
			} else {
				fmt.Fprintf(os.Stderr, "E_BIR: invalid program: %v\n", problem)
			}
			status = 1
		}
	}()
	path, err := os.Executable()
	if err != nil {
		fail("E_IO: %v", err)
	}
	exe, err := os.Open(path)
	if err != nil {
		fail("E_IO: %v", err)
	}
	defer exe.Close()
	if raw, ok := embedded(exe); ok {
		execute(loadProgram(raw), os.Stdin, os.Stdout)
		return 0
	}
	if embeddedNativeHive(exe) {
		return runEmbeddedNativeHive(path, os.Args[1:])
	}
	args := os.Args[1:]
	if len(args) > 0 && args[0] == nativeExampleCommand {
		return runNativeExample(args[1:])
	}
	if len(args) > 0 && args[0] == "lab-scalar-asm" {
		if len(args) != 3 {
			fail("E_USAGE: bvm lab-scalar-asm PROGRAM.comb FUNCTION")
		}
		p := loadProgram(readFile(args[1]))
		var found *stmt
		for i := range p.Statements {
			f := &p.Statements[i]
			if f.Op == "fn" && f.Name == args[2] {
				if found != nil {
					fail("E_AOT: more than one declaration for %s", args[2])
				}
				found = f
			}
		}
		if found == nil || p.Links[args[2]] != "" {
			fail("E_AOT: expected a local scalar function")
		}
		asm, ok := compileScalarAssembly(compileScalar(found))
		if !ok {
			fail("E_AOT: function is outside the experimental native subset")
		}
		if _, err := fmt.Print(asm); err != nil {
			fail("E_IO: %v", err)
		}
		return 0
	}
	if len(args) > 0 && args[0] == "build-native-hive" {
		return buildNativeHive(exe, args[1:])
	}
	if len(args) > 0 && args[0] == "combine" {
		if len(args) < 5 || args[1] != "-o" {
			fail("E_USAGE: bvm combine -o universal.hive first.hive second.hive ...")
		}
		if err := combineBundles(args[2], args[3:]); err != nil {
			fail("E_BPACK: %v", err)
		}
		return 0
	}
	if len(args) > 0 && (args[0] == "inspect" || args[0] == "verify") {
		verify := args[0] == "verify"
		usage := "E_USAGE: bvm inspect PROGRAM.hive | bvm verify [--no-declared-externals | --allow-requirement REQUIREMENT ...] PROGRAM.hive"
		if len(args) < 2 || !bundlePath(args[len(args)-1]) || (!verify && len(args) != 2) {
			fail("%s", usage)
		}
		var allowedRequirements map[string]bool
		options := args[1 : len(args)-1]
		if len(options) == 1 && options[0] == "--no-declared-externals" {
			allowedRequirements = map[string]bool{}
		} else if len(options) > 0 {
			allowedRequirements = map[string]bool{}
			for i := 0; i < len(options); i += 2 {
				if options[i] != "--allow-requirement" || i+1 == len(options) || strings.TrimSpace(options[i+1]) == "" {
					fail("%s", usage)
				}
				allowedRequirements[options[i+1]] = true
			}
		}
		if err := inspectBundle(args[len(args)-1], verify, allowedRequirements); err != nil {
			fail("E_BPACK: %v", err)
		}
		return 0
	}
	if len(args) == 2 && args[0] == "prepare" {
		if err := prepareBundle(args[1]); err != nil {
			fail("E_BPACK: %v", err)
		}
		return 0
	}
	bundleArgs := args
	if len(args) > 0 && args[0] == "run" {
		bundleArgs = args[1:]
	}
	if len(bundleArgs) > 0 && bundlePath(bundleArgs[0]) {
		p, _, err := readCompact(bundleArgs[0])
		if err != nil {
			fail("E_BPACK: %v", err)
		}
		if p != nil {
			if len(bundleArgs) != 1 {
				fail("E_BPACK: BIR program arguments are unsupported")
			}
			execute(p, os.Stdin, os.Stdout)
			return 0
		}
		if code, ok, err := warmLaunch(bundleArgs[0], bundleArgs[1:]); ok {
			if err != nil {
				fail("E_BPACK: %v", err)
			}
			return code
		}
		code, err := runBundle(bundleArgs[0], bundleArgs[1:])
		if err != nil {
			fail("E_BPACK: %v", err)
		}
		return code
	}
	if len(args) == 1 && args[0] == "--version" {
		fmt.Println("bvm", engineVersion, "(BIR 1, 2, 3)")
		return 0
	}
	if len(args) > 0 && (args[0] == "build" || (len(args) > 1 && (args[0] == "run" || args[0] == "check") && (sourcePath(args[1]) || len(args) > 2))) {
		return nativeBuild(exe, args[0], args[1:])
	}
	if len(args) == 2 && args[0] == "serve" {
		serve(loadProgram(readFile(args[1])), os.Stdin, os.Stdout)
		return 0
	}
	if len(args) == 3 && args[0] == "pack" {
		raw := readFile(args[1])
		if src, err := os.Stat(args[1]); err == nil {
			if dest, err := os.Stat(args[2]); err == nil && os.SameFile(src, dest) {
				fail("E_IO: input and output must differ")
			}
		}
		if err = pack(exe, raw, args[2]); err != nil {
			fail("E_IO: %v", err)
		}
		return 0
	}
	if len(args) == 1 || (len(args) == 2 && (args[0] == "run" || args[0] == "check")) {
		p := loadProgram(readFile(args[len(args)-1]))
		if len(args) == 1 || args[0] == "run" {
			execute(p, os.Stdin, os.Stdout)
		}
		return 0
	}
	nativeUsage()
	return 2
}
func main() { os.Exit(run()) }
