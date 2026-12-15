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
	"runtime"
	"strings"
)

const engineVersion = "1.1"
const magic = "BIRAPP01"
const toolMagic = "BEETOOL1"
const footerSize = 8 + sha256.Size + len(magic)

func embedded(exe *os.File) ([]byte, bool) {
	return readEmbedded(exe, 0)
}

func readEmbedded(exe *os.File, limit uint64) ([]byte, bool) {
	return readPayload(exe, limit, magic)
}

func readPayload(exe *os.File, limit uint64, tag string) ([]byte, bool) {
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
	if string(footer[8+sha256.Size:]) != tag {
		return nil, false
	}
	n := binary.LittleEndian.Uint64(footer)
	require(n > 0 && n <= uint64(size-int64(footerSize)), "invalid embedded program length")
	require(limit == 0 || n <= limit, "embedded program exceeds inspection size limit")
	raw := make([]byte, n)
	if _, err = exe.ReadAt(raw, size-int64(footerSize)-int64(n)); err != nil {
		fail("E_IO: %v", err)
	}
	sum := sha256.Sum256(raw)
	require(bytes.Equal(sum[:], footer[8:8+sha256.Size]), "embedded program checksum mismatch")
	return raw, true
}

// An installed compiler keeps its own compact Hive. Keep the executable
// prefix independent of the expansion size and read early uncompressed builds.
func readToolPayload(exe *os.File) ([]byte, int64, bool) {
	body, ok := readPayload(exe, 2*maxCompactBIR, toolMagic)
	if !ok {
		return nil, 0, false
	}
	trim := int64(len(body) + footerSize)
	if bytes.HasPrefix(body, []byte(compactMagic)) {
		raw, err := decodeCompact(bytes.NewReader(body), int64(len(body)))
		if err != nil {
			fail("E_TOOLCHAIN: %v", err)
		}
		return raw, trim, true
	}
	require(len(body) <= maxCompactBIR, "oversized compiler")
	return body, trim, true
}

func pack(exe *os.File, raw []byte, path string) error {
	return packWithOutputMode(exe, raw, path, false)
}

func packWithOutputMode(exe *os.File, raw []byte, path string, newOnly bool) error {
	return packImage(exe, raw, path, newOnly, magic, 0)
}

// Replace rather than nest the compiler when producing a new generation
// or a standalone application. trim is the size of the validated old payload
// and footer, zero for an unbundled runner.
func packImage(exe *os.File, raw []byte, path string, newOnly bool, tag string, trim int64) error {
	// Finish validation before touching the destination. Never overwrite the engine itself.
	if tag == toolMagic {
		compilerProgram(raw)
		var err error
		raw, err = encodeCompact(raw)
		if err != nil {
			return err
		}
	} else {
		loadProgram(raw)
	}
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
	stat, err := exe.Stat()
	if err != nil {
		return err
	}
	if trim < 0 || stat.Size() <= trim || len(tag) != len(magic) {
		return errors.New("invalid Bee executable prefix")
	}
	if _, err = io.CopyN(f, io.NewSectionReader(exe, 0, stat.Size()-trim), stat.Size()-trim); err != nil {
		return err
	}
	if _, err = f.Write(raw); err != nil {
		return err
	}
	var footer [footerSize]byte
	binary.LittleEndian.PutUint64(footer[:], uint64(len(raw)))
	sum := sha256.Sum256(raw)
	copy(footer[8:], sum[:])
	copy(footer[8+sha256.Size:], tag)
	if _, err = f.Write(footer[:]); err != nil {
		return err
	}
	if err = f.Chmod(0755); err != nil {
		return err
	}
	if err = f.Close(); err != nil {
		return err
	}
	if newOnly {
		return os.Link(f.Name(), path)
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

// On Linux the installed name can already refer to the next release.
// Read and re-execute the kernel's reference to this exact engine image.
func runningEnginePath() (string, error) {
	if runtime.GOOS == "linux" {
		return "/proc/self/exe", nil
	}
	return os.Executable()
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
	path, err := runningEnginePath()
	if err != nil {
		fail("E_IO: %v", err)
	}
	exe, err := os.Open(path)
	if err != nil {
		fail("E_IO: %v", err)
	}
	defer exe.Close()
	if raw, ok := embedded(exe); ok {
		program := loadEmbeddedProgram(raw)
		if len(os.Args) == 2 && os.Args[1] == "--serve" {
			serve(program, os.Stdin, os.Stdout)
		} else {
			execute(program, os.Stdin, os.Stdout)
		}
		return 0
	}
	return dispatch(exe)
}

func dispatchFull(exe *os.File) int {
	var err error
	if embeddedNativeHive(exe) {
		return runEmbeddedNativeHive(exe, os.Args[1:])
	}
	args := os.Args[1:]
	if len(args) > 0 && args[0] == nativeExampleCommand {
		return runNativeExample(args[1:])
	}
	if len(args) > 0 && args[0] == "build-native-hive" {
		return buildNativeHive(exe, args[1:])
	}
	if len(args) > 0 && args[0] == "combine" {
		if len(args) < 5 || args[1] != "-o" {
			fail("E_USAGE: %s", combineUsage)
		}
		if err := combineBundles(args[2], args[3:]); err != nil {
			fail("E_BPACK: %v", err)
		}
		return 0
	}
	if len(args) > 0 && args[0] == "toolchain" {
		if len(args) != 8 || args[1] != "--expect-sha256" || args[5] != "--runner-sha256" {
			fail("E_USAGE: bvm toolchain --expect-sha256 HEX INPUT.hive OUTPUT --runner-sha256 HEX RUNNER")
		}
		if err := packPinnedToolchain(args[2], args[3], args[4], args[6], args[7]); err != nil {
			fail("E_TOOLCHAIN: %v", err)
		}
		return 0
	}
	if len(args) > 0 && args[0] == "renew-hive" {
		if err := renewHive(args[1:], exe, os.Stdout); err != nil {
			fail("E_HIVE_RENEWAL: %v", err)
		}
		return 0
	}
	if len(args) > 0 && args[0] == "check-hive-stdio" {
		if err := checkHiveStdio(args[1:], exe, os.Stdout); err != nil {
			fail("E_HIVE_BEHAVIOR: %v", err)
		}
		return 0
	}
	if len(args) > 0 && args[0] == "replace-hive-library" {
		if err := replaceHiveLibrary(args[1:], os.Stdout); err != nil {
			fail("E_HIVE_REPLACEMENT: %v", err)
		}
		return 0
	}
	if len(args) > 0 && args[0] == "slice-hive" {
		if err := sliceHive(args[1:]); err != nil {
			fail("E_BPACK: %v", err)
		}
		return 0
	}
	if len(args) > 0 && args[0] == "export-hive-file" {
		if err := exportHiveFile(args[1:]); err != nil {
			fail("E_BPACK: %v", err)
		}
		return 0
	}
	if len(args) > 0 && args[0] == "export-hive-files" {
		if err := exportHiveFiles(args[1:]); err != nil {
			fail("E_BPACK: %v", err)
		}
		return 0
	}
	if len(args) > 0 && args[0] == "export-native" {
		if len(args) < 4 || args[2] != "-o" || !bundlePath(args[1]) {
			fail("E_USAGE: %s", exportNativeUsage)
		}
		opts := args[4:]
		var platform string
		if len(opts) >= 2 && opts[0] == "--target" {
			host, arch, ok := strings.Cut(opts[1], "/")
			if !ok || !exactSnapshotPlatform(host, arch) {
				fail("E_USAGE: %s", exportNativeUsage)
			}
			platform = opts[1]
			opts = opts[2:]
		}
		opts, newOnly := newRecoveryOutput(opts)
		snapshot, _, digest, ok := recoveryOptions(opts)
		if !ok || snapshot != "" || ((newOnly || platform != "") && digest == "") {
			fail("E_USAGE: %s", exportNativeUsage)
		}
		if err := exportNativeSnapshot(exe, args[1], args[3], digest, platform, newOnly); err != nil {
			fail("E_BPACK: %v", err)
		}
		return 0
	}
	if len(args) > 0 && args[0] == "recover" {
		if len(args) < 4 || args[2] != "-o" || !bundlePath(args[3]) {
			fail("E_USAGE: %s", recoverHiveUsage)
		}
		opts, newOnly := newRecoveryOutput(args[4:])
		snapshot, compress, digest, ok := recoveryOptions(opts)
		if !ok || (newOnly && digest == "") {
			fail("E_USAGE: %s", recoverHiveUsage)
		}
		if err := recoverStandaloneHive(exe, args[1], args[3], digest, snapshot, compress, newOnly); err != nil {
			fail("E_BPACK: %v", err)
		}
		return 0
	}
	if len(args) > 0 && args[0] == "diff-hive" {
		var opts hiveDiffOptions
		before, after, ok := opts.parse(args[1:])
		if !ok {
			fail("E_USAGE: %s", diffHiveUsage)
		}
		if err := diffHiveWithOptions(before, after, opts, os.Stdout); err != nil {
			if errors.Is(err, errHiveDifference) {
				return 3
			}
			fail("E_BPACK: %v", err)
		}
		return 0
	}
	if len(args) > 0 && args[0] == "diff-native-contract" {
		status, err := diffNativeContract(args[1:], os.Stdout)
		if err != nil {
			fail("%v", err)
		}
		return status
	}
	if len(args) > 0 && args[0] == "inspect-glibc" {
		status, err := inspectGLIBC(args[1:], os.Stdout)
		if err != nil {
			fail("E_GLIBC: %v", err)
		}
		return status
	}
	if len(args) > 0 && args[0] == "inspect-native-contract" {
		var digest string
		switch len(args) {
		case 2:
		case 4:
			_, parsed, ok := verifyOptions(args[1:3])
			if !ok || parsed == "" {
				fail("E_USAGE: %s", inspectNativeContractUsage)
			}
			digest = parsed
		default:
			fail("E_USAGE: %s", inspectNativeContractUsage)
		}
		if err := inspectNativeContract(args[len(args)-1], digest, os.Stdout); err != nil {
			fail("E_NATIVE_CONTRACT: %v", err)
		}
		return 0
	}
	if len(args) > 1 && (args[0] == "verify" || args[0] == "run") && args[1] == "--publication" {
		code, err := usePublication(args, exe)
		if err != nil {
			fail("E_BPACK: %v", err)
		}
		return code
	}
	if len(args) > 0 && (args[0] == "inspect" || args[0] == "verify") {
		verify := args[0] == "verify"
		if len(args) < 2 {
			fail("E_USAGE: %s", verifyHiveUsage)
		}
		file := args[len(args)-1]
		options := args[1 : len(args)-1]
		standalone := len(options) > 0 && options[0] == "--standalone"
		embedded := len(options) > 0 && options[0] == "--embedded-native"
		if standalone || embedded {
			options = options[1:]
		}
		if (!standalone && !bundlePath(file)) || (!verify && embedded) {
			fail("E_USAGE: %s", verifyHiveUsage)
		}
		var target string
		if embedded && len(options) >= 2 && options[0] == "--target" {
			target = options[1]
			host, arch, ok := strings.Cut(target, "/")
			if !ok || !exactSnapshotPlatform(host, arch) {
				fail("E_USAGE: %s", verifyHiveUsage)
			}
			options = options[2:]
		}
		allowed, digest, ok := verifyOptions(options)
		if !ok || (!verify && allowed != nil) || (target != "" && digest == "") {
			fail("E_USAGE: %s", verifyHiveUsage)
		}
		if embedded {
			if err := verifyNativeHiveSnapshot(file, allowed, digest, target); err != nil {
				fail("E_BPACK: %v", err)
			}
			return 0
		}
		if err := inspectBundle(file, verify, standalone, allowed, digest); err != nil {
			fail("E_BPACK: %v", err)
		}
		return 0
	}
	if len(args) > 0 && args[0] == "prepare" {
		if len(args) < 2 {
			fail("E_USAGE: %s", prepareHiveUsage)
		}
		allowed, digest, ok := verifyOptions(args[1 : len(args)-1])
		if !ok {
			fail("E_USAGE: %s", prepareHiveUsage)
		}
		if err := prepareBundle(args[len(args)-1], allowed, digest); err != nil {
			fail("E_BPACK: %v", err)
		}
		return 0
	}
	if len(args) > 1 && args[0] == "run" && args[1] == "--expect-sha256" {
		if len(args) < 4 || !bundlePath(args[3]) {
			fail("E_USAGE: %s", pinnedHiveUsage)
		}
		_, digest, ok := verifyOptions(args[1:3])
		if !ok {
			fail("E_USAGE: %s", pinnedHiveUsage)
		}
		code, err := runPinnedHive(args[3], digest, args[4:], nil)
		if err != nil {
			fail("E_BPACK: %v", err)
		}
		return code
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
	if len(args) >= 2 && args[0] == "pack" && args[1] == "--expect-sha256" {
		switch {
		case len(args) == 5:
			err = packPinnedHive(exe, args[2], args[3], args[4])
		case len(args) == 8 && args[5] == "--runner-sha256":
			err = packPinnedWithRunner(args[2], args[3], args[4], args[6], args[7])
		default:
			fail("E_USAGE: %s", pinnedPackUsage)
		}
		if err != nil {
			fail("E_BPACK: %v", err)
		}
		return 0
	}
	if len(args) == 3 && args[0] == "pack" {
		installed := engineInstallPath(exe)
		if src, err := os.Stat(args[1]); err == nil {
			if dest, err := os.Stat(args[2]); err == nil && os.SameFile(src, dest) {
				fail("E_IO: input and output must differ")
			}
		}
		var raw []byte
		if bundlePath(args[1]) {
			raw, err = standaloneHiveComb(args[1])
			if err != nil {
				fail("E_BPACK: %v", err)
			}
		} else {
			raw = readFile(args[1])
		}
		protectEngineOutput(exe, installed, args[2])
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
	fmt.Fprintln(os.Stderr, "       bvm build SOURCE --target native -o NEW --runner-sha256 HEX RUNNER")
	fmt.Fprintln(os.Stderr, "       "+exportNativeUsage)
	fmt.Fprintln(os.Stderr, "       "+exportHiveFileUsage)
	fmt.Fprintln(os.Stderr, "       "+diffHiveUsage)
	fmt.Fprintln(os.Stderr, "       "+checkHiveStdioUsage)
	fmt.Fprintln(os.Stderr, "       "+publicationUsage)
	fmt.Fprintln(os.Stderr, "       "+renewHiveUsage)
	fmt.Fprintln(os.Stderr, "       bvm toolchain --expect-sha256 HEX INPUT.hive OUTPUT --runner-sha256 HEX RUNNER")
	fmt.Fprintln(os.Stderr, "       "+inspectNativeContractUsage)
	return 2
}
func main() { os.Exit(run()) }
