package main

import (
	"debug/buildinfo"
	"errors"
	"os"
	"strings"
)

func packPinnedWithRunner(hiveDigest, hive, output, runnerDigest, runner string) error {
	staged, err := stagePureRunner(runner, runnerDigest)
	if err != nil {
		return err
	}
	defer os.Remove(staged.Name())
	defer staged.Close()
	return packPinnedHiveAs(staged, hiveDigest, hive, output, true)
}

func stagePureRunner(runner, digest string) (*os.File, error) {
	return stageTaggedRunner(runner, digest, "bee_pure_runner")
}

func stageTaggedRunner(runner, digest, tag string) (*os.File, error) {
	digest = strings.ToLower(digest)
	if !validHash(digest) {
		return nil, errors.New("invalid Bee runner SHA-256")
	}
	staged, err := stagePinnedHive(runner, digest)
	if err != nil {
		return nil, err
	}
	if err := verifyTaggedRunner(staged, tag); err != nil {
		staged.Close()
		os.Remove(staged.Name())
		return nil, err
	}
	return staged, nil
}

func verifyTaggedRunner(file *os.File, tag string) error {
	description := "expected an unbundled CGO-free Bee pure runner"
	if tag == "bee_toolchain_v2" {
		description = "expected an unbundled CGO-free Bee toolchain runner"
	}
	stat, err := file.Stat()
	if err != nil {
		return err
	}
	if stat.Size() < int64(footerSize) {
		return errors.New(description)
	}
	var trailer [len(magic)]byte
	if _, err := file.ReadAt(trailer[:], stat.Size()-int64(len(trailer))); err != nil {
		return err
	}
	if string(trailer[:]) == magic || string(trailer[:]) == toolMagic || string(trailer[:]) == nativeHiveTrailer {
		return errors.New("the Bee runner already has an embedded delivery")
	}
	host, arch := archivedExecutablePlatform(file)
	info, err := buildinfo.Read(file)
	if !exactSnapshotPlatform(host, arch) || err != nil || info.Path != "b-lang/bvm" {
		return errors.New(description)
	}
	settings := map[string]string{}
	for _, entry := range info.Settings {
		settings[entry.Key] = entry.Value
	}
	if settings["GOOS"] != host || settings["GOARCH"] != arch || !runnerSettings(settings, tag) {
		return errors.New(description)
	}
	return nil
}

// The build tag is part of the driver ABI. A raw-only runner cannot load
// a compact compiler even when its platform and module identity match.
func runnerSettings(settings map[string]string, tag string) bool {
	return settings["CGO_ENABLED"] == "0" && settings["-tags"] == tag &&
		(settings["-buildmode"] == "" || settings["-buildmode"] == "exe")
}
