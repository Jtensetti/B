//go:build bee_native_cabi && linux && (amd64 || arm64) && cgo

package main

import (
	"crypto/sha256"
	"fmt"
	"os"
	"path/filepath"
)

func nativeBaseline(path, digest, edition string) nativeContract {
	if digest != "" {
		verified, err := stagePinnedHive(path, digest)
		if err != nil {
			fail("E_NATIVE_BASELINE: %v", err)
		}
		defer os.Remove(verified.Name())
		defer verified.Close()
		bundle, err := openBundleFile(verified)
		if err != nil {
			fail("E_NATIVE_BASELINE: %v", err)
		}
		defer bundle.release()
		return baselineContract(bundle, edition)
	}

	info, err := os.Stat(path)
	if err != nil || !info.Mode().IsRegular() {
		fail("E_NATIVE_BASELINE: expected an existing Hive or standalone file: %s", path)
	}
	bundle, err := openBundle(path)
	if err != nil {
		fail("E_NATIVE_BASELINE: %v", err)
	}
	defer bundle.release()
	return baselineContract(bundle, edition)
}

func baselineContract(bundle *bundle, edition string) nativeContract {
	if len(bundle.manifest.Targets) == 1 && bundle.manifest.Targets[0].Entry == "app" &&
		len(bundle.manifest.Targets[0].Files) == 1 && bundle.manifest.Targets[0].Files[0].Path == "app" {
		// A recovered Hive contains the original executable, not a second copy
		// of its contract. Verify both layers before trusting the buried examples.
		original, err := os.CreateTemp("", ".bee-native-baseline-*")
		if err != nil {
			fail("E_NATIVE_BASELINE: %v", err)
		}
		defer os.Remove(original.Name())
		defer original.Close()
		if err := verifiedSnapshotExecutable(bundle, original); err != nil {
			fail("E_NATIVE_BASELINE: %v", err)
		}
		inner, err := openBundleFile(original)
		if err != nil {
			fail("E_NATIVE_BASELINE: %v", err)
		}
		defer inner.release()
		return readSealedNativeContract(inner, edition)
	}
	return readSealedNativeContract(bundle, edition)
}

func readSealedNativeContract(bundle *bundle, edition string) nativeContract {
	if nativeSourceEdition(bundle.manifest.Edition) != edition {
		fail("E_NATIVE_BASELINE: application edition %s differs from the accepted edition %s", edition, bundle.manifest.Edition)
	}
	target, err := bundle.selectTarget()
	if err != nil {
		fail("E_NATIVE_BASELINE: %v", err)
	}
	contract, err := readNativeContract(bundle, target)
	if err != nil {
		fail("E_NATIVE_BASELINE: %v", err)
	}
	if err := bundle.release(); err != nil {
		fail("E_NATIVE_BASELINE: %v", err)
	}
	return contract
}

// The fingerprint covers the same bytes consumed by the compiler, including
// imports of imports. Relative names make a relocated project equivalent.
func nativeApplicationHash(entry string, source []byte, imports map[string][]byte) string {
	root, err := filepath.Abs(filepath.Dir(entry))
	if err != nil {
		fail("E_NATIVE_BASELINE: %v", err)
	}
	h := sha256.New()
	fmt.Fprintf(h, "bee-native-app-v1\x00%x", sha256.Sum256(source))
	digests := map[string][sha256.Size]byte{}
	for path, data := range imports {
		name, err := filepath.Rel(root, path)
		if err != nil {
			fail("E_NATIVE_BASELINE: %v", err)
		}
		digests[filepath.ToSlash(name)] = sha256.Sum256(data)
	}
	for _, name := range sortedModuleNames(digests) {
		fmt.Fprintf(h, "%s\x00%x", name, digests[name])
	}
	return fmt.Sprintf("%x", h.Sum(nil))
}
