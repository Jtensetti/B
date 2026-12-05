//go:build bee_native_cabi && linux && (amd64 || arm64) && cgo

package main

import (
	"bytes"
	"crypto/sha256"
	"encoding/json"
	"fmt"
	"io"
	"os"
	"path/filepath"
)

const nativeContractPath = "native-contract/v1.json"

type nativeContract struct {
	ApplicationSHA256 string `json:"application_sha256"`
	Examples          []byte `json:"examples"`
}

func nativeBaseline(path, digest string) nativeContract {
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
		return baselineContract(bundle)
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
	return baselineContract(bundle)
}

func baselineContract(bundle *bundle) nativeContract {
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
		return readSealedNativeContract(inner)
	}
	return readSealedNativeContract(bundle)
}

func readSealedNativeContract(bundle *bundle) nativeContract {
	target, err := bundle.selectTarget()
	if err != nil {
		fail("E_NATIVE_BASELINE: %v", err)
	}
	files, err := bundle.validateFiles(target)
	if err != nil {
		fail("E_NATIVE_BASELINE: %v", err)
	}
	row, exists := files[nativeContractPath]
	if !exists {
		fail("E_NATIVE_BASELINE: no sealed native examples; first seal the trusted old library with --native-examples")
	}
	if bundle.manifest.Edition != "0.38" || row.Executable || row.Size > 32<<10 {
		fail("E_NATIVE_BASELINE: unsupported native contract")
	}
	var raw bytes.Buffer
	if err := bundle.writeBlob(&raw, row); err != nil {
		fail("E_NATIVE_BASELINE: %v", err)
	}
	var contract nativeContract
	decoder := json.NewDecoder(&raw)
	decoder.DisallowUnknownFields()
	if err := decoder.Decode(&contract); err != nil || decoder.Decode(new(any)) != io.EOF ||
		!validHash(contract.ApplicationSHA256) || len(contract.Examples) == 0 || len(contract.Examples) > maxNativeExamplesBytes {
		fail("E_NATIVE_BASELINE: invalid native contract")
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
