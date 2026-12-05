package main

import (
	"errors"
	"os"
	"strings"
)

const recoverHiveUsage = "bvm recover EXECUTABLE -o RESTORED.hive [--native-snapshot [--compress]] [--expect-sha256 HEX]"

func recoveryOptions(args []string) (native, compress bool, digest string, ok bool) {
	native = len(args) > 0 && args[0] == "--native-snapshot"
	if native {
		args = args[1:]
		if len(args) > 0 && args[0] == "--compress" {
			compress = true
			args = args[1:]
		}
	}
	if len(args) == 0 {
		return native, compress, "", true
	}
	if len(args) != 2 || args[0] != "--expect-sha256" {
		return false, false, "", false
	}
	_, digest, ok = verifyOptions(args)
	return native, compress, digest, ok
}

func recoverStandaloneHive(engine *os.File, input, output, digest string, native, compress bool) error {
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
	// Native snapshot recovery authenticates the complete executable as it
	// copies it into the output. Portable recovery consumes just its Comb,
	// so it must parse that Comb from the exact receipt-authorized input.
	if !native && digest != "" {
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
	if native {
		if !hasLibraries {
			return errors.New("--native-snapshot requires a standalone Bee executable with embedded native libraries")
		}
		return recoverNativeSnapshot(source, info.Size(), output, digest, compress)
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
	if err == nil {
		writeProduct(output, hive)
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
