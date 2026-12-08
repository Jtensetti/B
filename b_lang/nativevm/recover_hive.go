package main

import (
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"strings"
)

const recoverHiveUsage = "bvm recover EXECUTABLE -o RESTORED.hive [--native-snapshot|--executable-snapshot [--compress]] [--expect-sha256 HEX [--new]]"

func recoveryOptions(args []string) (snapshot string, compress bool, digest string, ok bool) {
	if len(args) > 0 && (args[0] == "--native-snapshot" || args[0] == "--executable-snapshot") {
		snapshot, args = args[0], args[1:]
		if len(args) > 0 && args[0] == "--compress" {
			compress = true
			args = args[1:]
		}
	}
	if len(args) == 0 {
		return snapshot, compress, "", true
	}
	if len(args) != 2 || args[0] != "--expect-sha256" {
		return "", false, "", false
	}
	_, digest, ok = verifyOptions(args)
	return snapshot, compress, digest, ok
}

func newRecoveryOutput(args []string) ([]string, bool) {
	if len(args) > 0 && args[len(args)-1] == "--new" {
		return args[:len(args)-1], true
	}
	return args, false
}

func recoverStandaloneHive(engine *os.File, input, output, digest, snapshot string, compress, newOnly bool) error {
	info, err := os.Stat(input)
	if err != nil {
		return err
	}
	if !info.Mode().IsRegular() {
		return errors.New("expected a regular standalone Bee executable")
	}
	source, err := os.Open(input)
	if err != nil {
		return err
	}
	defer source.Close()
	info, err = source.Stat()
	if err != nil || !info.Mode().IsRegular() {
		return errors.New("expected a regular standalone Bee executable")
	}
	if dest, err := os.Stat(output); err == nil {
		if os.SameFile(info, dest) {
			return errors.New("output would overwrite the standalone executable")
		}
		engineInfo, err := engine.Stat()
		if err != nil {
			return err
		}
		if os.SameFile(engineInfo, dest) {
			return errors.New("output would overwrite the Bee engine")
		}
	}
	// Exact executable snapshots verify the bytes copied into the archive.
	// Portable recovery consumes just its Comb, so parse that from the
	// receipt-authorized input rather than reopening the original.
	if snapshot == "" && digest != "" {
		stage, err := stagePinnedFile(source, digest)
		if err != nil {
			return err
		}
		defer os.Remove(stage.Name())
		defer stage.Close()
		source = stage
	}
	hasLibraries, err := hasNativeHiveTrailer(source)
	if err != nil {
		return err
	}
	if snapshot == "--executable-snapshot" {
		return writeExecutableSnapshot(source, info.Size(), output, digest, compress, newOnly, verifiedArchivedExecutable)
	}
	if snapshot == "--native-snapshot" {
		if !hasLibraries {
			return errors.New("--native-snapshot requires a standalone Bee executable with embedded native libraries")
		}
		return recoverNativeSnapshot(source, info.Size(), output, digest, compress, newOnly)
	}
	if hasLibraries {
		return errors.New("only pure Bee standalone executables can be recovered as portable Hive; use --native-snapshot to retain the target ABI")
	}
	raw, ok := readEmbedded(source, maxCompactBIR)
	if !ok {
		return errors.New("not a supported standalone Bee executable")
	}
	p := loadProgram(raw)
	if strings.TrimSpace(p.Edition) == "" {
		return errors.New("portable Hive recovery requires an explicit embedded language edition")
	}
	if usesNativeProvider(p) {
		return errors.New("portable Hive recovery cannot include external native libraries")
	}
	hive, err := encodeCompact(raw)
	if err != nil {
		return err
	}
	if !newOnly {
		writeProduct(output, hive)
		return nil
	}
	stage, err := os.CreateTemp(filepath.Dir(output), ".bee-recover-portable-*")
	if err != nil {
		return err
	}
	defer os.Remove(stage.Name())
	defer stage.Close()
	if _, err := stage.Write(hive); err != nil {
		return err
	}
	if err := stage.Close(); err != nil {
		return err
	}
	return publishRecovered(stage.Name(), output, true)
}

// Installing a recovery into a new path must not replace an earlier delivery.
// Link publishes the completed file and checks that the name is free atomically.
func publishRecovered(stage, output string, newOnly bool) error {
	if !newOnly {
		return os.Rename(stage, output)
	}
	err := os.Link(stage, output)
	if errors.Is(err, os.ErrExist) {
		return fmt.Errorf("recovery output already exists: %w", err)
	}
	return err
}

func usesNativeProvider(p *program) bool {
	for _, stmt := range p.Statements {
		if containsNativeCall(stmt.Expression) || containsNativeCall(stmt.Requires) || containsNativeCall(stmt.Ensures) {
			return true
		}
	}
	for _, module := range p.Modules {
		if usesNativeProvider(module) {
			return true
		}
	}
	return false
}

func containsNativeCall(e *expr) bool {
	if e == nil {
		return false
	}
	if e.Op == "native_cabi_v1" {
		return true
	}
	for _, child := range e.Operands {
		if containsNativeCall(child) {
			return true
		}
	}
	return false
}
