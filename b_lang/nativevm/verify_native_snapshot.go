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
	if err := verifiedSnapshotExecutable(archive, executable); err != nil {
		return err
	}
	fmt.Printf("Verified exact executable in %s\n", name)
	return nil
}
