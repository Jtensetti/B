package main

import (
	"errors"
	"os"
	"strings"
)

const recoverHiveUsage = "bvm recover EXECUTABLE -o RESTORED.hive [--expect-sha256 HEX]"

func recoverStandaloneHive(engine *os.File, input, output, digest string) error {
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
	if err := verifyFileDigest(source, digest); err != nil {
		return err
	}
	hasLibraries, err := hasNativeHiveTrailer(source)
	if err != nil {
		return err
	}
	if hasLibraries {
		return errors.New("only pure Bee standalone executables can be recovered as portable Hive")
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
