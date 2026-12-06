package main

import (
	"fmt"
	"os"
	"strings"
)

// Verify both the Hive's receipt and the archived executable without
// publishing, rebuilding, or running that executable.
func verifyNativeHiveSnapshot(name string, allowed map[string]bool, digest, platform string) error {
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
	requirements := archive.manifest.ExternalRequirements
	var selected *bundleTarget
	if platform != "" {
		if digest == "" {
			return fmt.Errorf("targeted executable verification requires --expect-sha256")
		}
		selected, err = selectExactSnapshotTarget(archive, platform)
		if err != nil {
			return err
		}
		// In an exact multi-target snapshot only the selected ABI applies.
		requirements = []string{snapshotABI(selected.OS, selected.Arch)}
	}
	if err := checkExternalRequirements(requirements, allowed); err != nil {
		return err
	}
	executable, err := os.CreateTemp("", ".bee-verify-native-*")
	if err != nil {
		return err
	}
	defer os.Remove(executable.Name())
	defer executable.Close()
	if selected != nil {
		if _, err := verifiedSnapshotTarget(archive, executable, selected, requirements); err != nil {
			return err
		}
		fmt.Printf("Verified exact executable for %s in %s\n", platform, name)
		return nil
	}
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

func selectExactSnapshotTarget(archive *bundle, platform string) (*bundleTarget, error) {
	if err := validateExactSnapshotMembers(archive); err != nil {
		return nil, err
	}
	host, arch, _ := strings.Cut(platform, "/")
	for i := range archive.manifest.Targets {
		target := &archive.manifest.Targets[i]
		if target.OS == host && target.Arch == arch {
			return target, nil
		}
	}
	return nil, fmt.Errorf("no exact target %s in Hive", platform)
}

func validateExactSnapshotMembers(archive *bundle) error {
	if !exactSnapshotABISet(archive) {
		return fmt.Errorf("expected a multi-target executable Hive declaring only its platform ABIs")
	}
	blobs := make(map[string]bool)
	for _, target := range archive.manifest.Targets {
		name := "blobs/" + target.Files[0].SHA256
		if archive.members[name] == nil {
			return fmt.Errorf("snapshot is missing a declared executable")
		}
		blobs[name] = true
	}
	if len(archive.members) != len(blobs)+1 {
		return fmt.Errorf("snapshot contains members outside the declared executables")
	}
	return nil
}

// Visit each original only after verifying it against the outer snapshot.
// The caller must pin the whole archive and must not publish partial results.
func walkExactMultiTargetSnapshot(archive *bundle, executable *os.File, collect func(bundleTarget)) error {
	if err := validateExactSnapshotMembers(archive); err != nil {
		return err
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
