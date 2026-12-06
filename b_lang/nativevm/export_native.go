package main

import (
	"errors"
	"io"
	"os"
	"path/filepath"
	"slices"
	"strings"
)

const exportNativeUsage = "bvm export-native SNAPSHOT.hive -o EXECUTABLE [--expect-sha256 HEX] | bvm export-native SNAPSHOT.hive -o NEW --target OS/ARCH --expect-sha256 HEX"

func exportNativeSnapshot(engine *os.File, input, output, digest, platform string) error {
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
	if platform == "" {
		if err := verifiedSnapshotExecutable(archive, temp); err != nil {
			return err
		}
	} else {
		if !exactSnapshotABISet(archive) {
			return errors.New("target export requires a multi-target executable Hive declaring only its platform ABIs")
		}
		host, arch, _ := strings.Cut(platform, "/")
		var target *bundleTarget
		for i := range archive.manifest.Targets {
			t := &archive.manifest.Targets[i]
			if t.OS == host && t.Arch == arch {
				target = t
				break
			}
		}
		if target == nil {
			return errors.New("no exact target " + platform + " in Hive")
		}
		if _, err := verifiedSnapshotTarget(archive, temp, target, []string{snapshotABI(host, arch)}); err != nil {
			return err
		}
	}
	if err := temp.Chmod(0755); err != nil {
		return err
	}
	if err := temp.Close(); err != nil {
		return err
	}
	if platform != "" {
		// Targeted recovery never replaces an existing path, even if one
		// appeared after receipt verification.
		return os.Link(temp.Name(), output)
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
	return verifiedSnapshotTarget(archive, dest, &archive.manifest.Targets[0], archive.manifest.ExternalRequirements)
}

func verifiedSnapshotTarget(archive *bundle, dest *os.File, target *bundleTarget, requirements []string) (*bundleManifest, error) {
	return readSnapshotTarget(archive, dest, target, requirements, verifiedArchivedExecutable)
}

func readSnapshotTarget(archive *bundle, dest *os.File, target *bundleTarget, requirements []string,
	inspect func(*os.File) (*bundleManifest, error),
) (*bundleManifest, error) {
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
	embedded, err := inspect(dest)
	if err != nil {
		return nil, err
	}
	if embedded.Edition != archive.manifest.Edition || embedded.Targets[0].OS != target.OS ||
		embedded.Targets[0].Arch != target.Arch ||
		!slices.Equal(embedded.ExternalRequirements, requirements) {
		return nil, errors.New("snapshot metadata differs from the original executable")
	}
	return embedded, nil
}
