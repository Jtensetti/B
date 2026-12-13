package main

import (
	"bytes"
	"errors"
	"os"
	"strings"
)

const pinnedPackUsage = "bvm pack --expect-sha256 HEX INPUT.hive OUTPUT [--runner-sha256 HEX RUNNER]"

func packPinnedHive(exe *os.File, digest, name, output string) error {
	return packPinnedHiveAs(exe, digest, name, output, false)
}

func packPinnedHiveAs(exe *os.File, digest, name, output string, requireEdition bool) error {
	return packPinnedImage(exe, digest, name, output, requireEdition, magic)
}

const beeCompilerEdition = "0.39-preview"

func packPinnedToolchain(digest, name, output, runnerDigest, runner string) error {
	staged, err := stageTaggedRunner(runner, runnerDigest, "bee_toolchain_v2")
	if err != nil {
		return err
	}
	defer os.Remove(staged.Name())
	defer staged.Close()
	return packPinnedImage(staged, digest, name, output, true, toolMagic)
}

func compilerProgram(raw []byte) *program {
	p := loadProgram(raw)
	require(p.Version == 2 && p.Rules == 1 && p.Edition == beeCompilerEdition && len(p.Statements) > 0 && !usesNativeProvider(p), "expected standalone Bee Preview Comb v2")
	return p
}

func packPinnedImage(exe *os.File, digest, name, output string, requireEdition bool, tag string) error {
	digest = strings.ToLower(digest)
	if !validHash(digest) || !bundlePath(name) || output == "" {
		return errors.New(pinnedPackUsage)
	}
	if _, err := os.Lstat(output); !os.IsNotExist(err) {
		if err != nil {
			return err
		}
		return errors.New("pinned pack output must be a new path")
	}
	stage, err := stagePinnedHive(name, digest)
	if err != nil {
		return err
	}
	defer os.Remove(stage.Name())
	defer stage.Close()
	raw, err := standaloneHiveCombFile(stage)
	if err != nil {
		return err
	}
	if tag != toolMagic && requireEdition && strings.TrimSpace(loadProgram(raw).Edition) == "" {
		return errors.New("a pure runner requires an explicit Bee edition for exact Hive recovery")
	}
	return packImage(exe, raw, output, true, tag, 0)
}

func standaloneHiveComb(name string) ([]byte, error) {
	return portableComb(name, false)
}

func portableComb(name string, running bool) ([]byte, error) {
	st, err := os.Stat(name)
	if err != nil {
		return nil, err
	}
	if !st.Mode().IsRegular() {
		return nil, errors.New("expected a regular Hive archive")
	}
	file, err := os.Open(name)
	if err != nil {
		return nil, err
	}
	defer file.Close()
	return portableCombFile(file, running)
}

func standaloneHiveCombFile(file *os.File) ([]byte, error) {
	return portableCombFile(file, false)
}

func portableCombFile(file *os.File, running bool) ([]byte, error) {
	info, err := file.Stat()
	if err != nil {
		return nil, err
	}
	if !info.Mode().IsRegular() {
		return nil, errors.New("expected a regular Hive archive")
	}
	p, raw, err := checkedCompactFile(file)
	if err != nil {
		return nil, err
	}
	if p != nil {
		if usesNativeProvider(p) {
			return nil, errors.New("standalone Hive conversion cannot discard native dependencies")
		}
		return raw, nil
	}

	archive, err := openBundleFile(file)
	if err != nil {
		return nil, err
	}
	if !running && len(archive.manifest.ExternalRequirements) != 0 {
		return nil, errors.New("Hive declares external requirements")
	}
	if len(archive.manifest.Targets) != 1 {
		return nil, errors.New("standalone Hive conversion needs one portable Comb target")
	}
	target := &archive.manifest.Targets[0]
	if target.OS != "any" || target.Arch != "any" || target.Entry != "@bir" {
		return nil, errors.New("standalone Hive conversion needs a portable Comb target")
	}
	files, err := archive.validateFiles(target)
	if err != nil {
		return nil, err
	}
	if !running && (len(files) != 1 || len(archive.members) != 2) {
		return nil, errors.New("standalone Hive conversion cannot discard other payloads")
	}
	spec := files[target.Args[0]]
	if spec.Executable || spec.Size <= 0 || spec.Size > maxCompactBIR {
		return nil, errors.New("invalid or oversized Comb payload")
	}
	var out bytes.Buffer
	if err := archive.writeBlob(&out, spec); err != nil {
		return nil, err
	}
	raw = out.Bytes()
	p = loadProgram(raw)
	if p.Edition != "" && p.Edition != archive.manifest.Edition {
		return nil, errors.New("Comb language edition does not match the Hive")
	}
	if usesNativeProvider(p) {
		return nil, errors.New("standalone Hive conversion cannot discard native dependencies")
	}
	return raw, nil
}
