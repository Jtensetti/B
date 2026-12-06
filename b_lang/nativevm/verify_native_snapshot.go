package main

import (
	"fmt"
	"os"
)

// Verify both the Hive's receipt and the archived executable without
// publishing, rebuilding, or running that executable.
func verifyNativeHiveSnapshot(name string, allowed map[string]bool, digest string) error {
	var source *os.File
	var err error
	if digest != "" {
		source, err = stagePinnedHive(name, digest)
	} else {
		source, err = os.Open(name)
	}
	if err != nil {
		return err
	}
	if digest != "" {
		defer os.Remove(source.Name())
	}
	defer source.Close()

	archive, err := openBundleFile(source)
	if err != nil {
		return err
	}
	if err := checkExternalRequirements(archive.manifest.ExternalRequirements, allowed); err != nil {
		return err
	}
	executable, err := os.CreateTemp("", ".bee-verify-native-*")
	if err != nil {
		return err
	}
	defer os.Remove(executable.Name())
	defer executable.Close()
	if len(archive.manifest.Targets) <= 1 {
		if err := verifiedSnapshotExecutable(archive, executable); err != nil {
			return err
		}
		fmt.Printf("Verified exact executable in %s\n", name)
		return nil
	}
	if digest == "" {
		return fmt.Errorf("multi-target executable verification requires --expect-sha256")
	}
	if err := walkExactMultiTargetSnapshot(archive, executable, nil); err != nil {
		return err
	}
	fmt.Printf("Verified %d exact executables in %s\n", len(archive.manifest.Targets), name)
	return nil
}

// Visit each original only after verifying it against the outer snapshot.
// The caller must pin the whole archive and must not publish partial results.
func walkExactMultiTargetSnapshot(archive *bundle, executable *os.File, collect func(bundleTarget)) error {
	if !exactSnapshotABISet(archive) {
		return fmt.Errorf("expected a multi-target executable Hive declaring only its platform ABIs")
	}
	blobs := make(map[string]bool)
	for _, target := range archive.manifest.Targets {
		blobs[target.Files[0].SHA256] = true
	}
	if len(archive.members) != len(blobs)+1 {
		return fmt.Errorf("snapshot contains members outside the declared executables")
	}
	for i := range archive.manifest.Targets {
		target := &archive.manifest.Targets[i]
		if err := executable.Truncate(0); err != nil {
			return err
		}
		if _, err := executable.Seek(0, 0); err != nil {
			return err
		}
		abi := snapshotABI(target.OS, target.Arch)
		inner, err := verifiedSnapshotTarget(archive, executable, target, []string{abi})
		if err != nil {
			return fmt.Errorf("%s/%s: %w", target.OS, target.Arch, err)
		}
		if collect != nil {
			collect(inner.Targets[0])
		}
	}
	return nil
}
