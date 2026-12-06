package main

import (
	"errors"
	"io"
	"os"
	"path/filepath"
	"slices"
)

const exportNativeUsage = "bvm export-native SNAPSHOT.hive -o EXECUTABLE [--expect-sha256 HEX]"

func exportNativeSnapshot(engine *os.File, input, output, digest string) error {
	st, err := os.Stat(input)
	if err != nil {
		return err
	}
	if !st.Mode().IsRegular() {
		return errors.New("expected a regular native Hive snapshot")
	}
	source, err := os.Open(input)
	if err != nil {
		return err
	}
	defer source.Close()
	st, err = source.Stat()
	if err != nil || !st.Mode().IsRegular() {
		return errors.New("expected a regular native Hive snapshot")
	}
	if dest, err := os.Stat(output); err == nil {
		own, err := engine.Stat()
		if err != nil {
			return err
		}
		if os.SameFile(st, dest) || os.SameFile(own, dest) {
			return errors.New("output would overwrite the snapshot or Bee engine")
		}
	}
	if digest != "" {
		stage, err := stagePinnedFile(source, digest)
		if err != nil {
			return err
		}
		defer os.Remove(stage.Name())
		defer stage.Close()
		source = stage
	}

	archive, err := openBundleFile(source)
	if err != nil {
		return err
	}
	temp, err := os.CreateTemp(filepath.Dir(output), ".bee-export-native-*")
	if err != nil {
		return err
	}
	defer os.Remove(temp.Name())
	defer temp.Close()
	if err := verifiedSnapshotExecutable(archive, temp); err != nil {
		return err
	}
	if err := temp.Chmod(0755); err != nil {
		return err
	}
	if err := temp.Close(); err != nil {
		return err
	}
	return os.Rename(temp.Name(), output)
}

// Unwrap the verified original executable without running it. The caller owns dest.
func verifiedSnapshotExecutable(archive *bundle, dest *os.File) error {
	_, err := verifiedSnapshotManifest(archive, dest)
	return err
}

func verifiedSnapshotManifest(archive *bundle, dest *os.File) (*bundleManifest, error) {
	if len(archive.manifest.Targets) != 1 || len(archive.members) != 2 {
		return nil, errors.New("expected a recovered Hive with exactly one native executable")
	}
	target := &archive.manifest.Targets[0]
	if !exactSnapshotPlatform(target.OS, target.Arch) || target.Entry != snapshotEntry(target.OS) || len(target.Args) != 0 {
		return nil, errors.New("expected a target-bound native Hive snapshot")
	}
	files, err := archive.validateFiles(target)
	if err != nil {
		return nil, err
	}
	app := files[target.Entry]
	if len(files) != 1 || !app.Executable || app.Size <= 0 {
		return nil, errors.New("snapshot must contain only the original executable")
	}
	// Use a writer wrapper so the checksum follows the standard ZIP reader,
	// independent of optional host-specific extraction codecs.
	if err := archive.writeBlob(struct{ io.Writer }{dest}, app); err != nil {
		return nil, err
	}
	embedded, err := verifiedArchivedExecutable(dest)
	if err != nil {
		return nil, err
	}
	if embedded.Edition != archive.manifest.Edition || embedded.Targets[0].OS != target.OS ||
		embedded.Targets[0].Arch != target.Arch ||
		!slices.Equal(embedded.ExternalRequirements, archive.manifest.ExternalRequirements) {
		return nil, errors.New("snapshot metadata differs from the original executable")
	}
	return embedded, nil
}
