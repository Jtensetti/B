package main

import (
	"debug/buildinfo"
	"errors"
	"os"
	"strings"
)

func packPinnedWithRunner(hiveDigest, hive, output, runnerDigest, runner string) error {
	runnerDigest = strings.ToLower(runnerDigest)
	if !validHash(runnerDigest) {
		return errors.New(pinnedPackUsage)
	}
	staged, err := stagePinnedHive(runner, runnerDigest)
	if err != nil {
		return err
	}
	defer os.Remove(staged.Name())
	defer staged.Close()
	if err := verifyPureRunner(staged); err != nil {
		return err
	}
	return packPinnedHiveAs(staged, hiveDigest, hive, output, true)
}

func verifyPureRunner(file *os.File) error {
	stat, err := file.Stat()
	if err != nil {
		return err
	}
	if stat.Size() < int64(footerSize) {
		return errors.New("expected an unbundled CGO-free Bee pure runner")
	}
	var trailer [len(magic)]byte
	if _, err := file.ReadAt(trailer[:], stat.Size()-int64(len(trailer))); err != nil {
		return err
	}
	if string(trailer[:]) == magic || string(trailer[:]) == nativeHiveTrailer {
		return errors.New("the Bee runner already has an embedded delivery")
	}
	host, arch := archivedExecutablePlatform(file)
	info, err := buildinfo.Read(file)
	if !exactSnapshotPlatform(host, arch) || err != nil || info.Path != "b-lang/bvm" {
		return errors.New("expected an unbundled CGO-free Bee pure runner")
	}
	settings := map[string]string{}
	for _, entry := range info.Settings {
		settings[entry.Key] = entry.Value
	}
	if settings["GOOS"] != host || settings["GOARCH"] != arch ||
		settings["CGO_ENABLED"] != "0" || settings["-tags"] != "bee_pure_runner" ||
		(settings["-buildmode"] != "" && settings["-buildmode"] != "exe") {
		return errors.New("expected an unbundled CGO-free Bee pure runner")
	}
	return nil
}
