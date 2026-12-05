package main

import (
	"bytes"
	"encoding/json"
	"errors"
	"io"
	"os"
	"slices"
	"unicode/utf8"
)

const inspectNativeContractUsage = "bvm inspect-native-contract [--expect-sha256 HEX] FILE"
const nativeContractPath = "native-contract/v1.json"
const maxNativeExamplesBytes = 16 << 10

type nativeContract struct {
	ApplicationSHA256 string `json:"application_sha256"`
	Examples          []byte `json:"examples"`
}

func readNativeContract(b *bundle, target *bundleTarget) (nativeContract, error) {
	var contract nativeContract
	files, err := b.validateFiles(target)
	if err != nil {
		return contract, err
	}
	row, exists := files[nativeContractPath]
	if !exists {
		return contract, errors.New("no sealed native examples; first seal the trusted old library with --native-examples")
	}
	if (b.manifest.Edition != "0.38" && b.manifest.Edition != "0.39-preview") || row.Executable || row.Size > 32<<10 {
		return contract, errors.New("unsupported native contract")
	}
	var raw bytes.Buffer
	if err := b.writeBlob(&raw, row); err != nil {
		return contract, err
	}
	decoder := json.NewDecoder(&raw)
	decoder.DisallowUnknownFields()
	if err := decoder.Decode(&contract); err != nil || decoder.Decode(new(any)) != io.EOF ||
		!validHash(contract.ApplicationSHA256) || len(contract.Examples) == 0 || len(contract.Examples) > maxNativeExamplesBytes {
		return nativeContract{}, errors.New("invalid native contract")
	}
	return contract, nil
}

type inspectedNativeContract struct {
	Edition           string `json:"edition"`
	Target            string `json:"target"`
	ApplicationSHA256 string `json:"application_sha256"`
	Examples          string `json:"examples"`
}

func inspectNativeContract(name, digest string, output io.Writer) error {
	report, err := loadNativeContract(name, digest)
	if err != nil {
		return err
	}
	return json.NewEncoder(output).Encode(report)
}

// Inspection never starts the artifact or needs its target's libraries.
func loadNativeContract(name, digest string) (inspectedNativeContract, error) {
	var zero inspectedNativeContract
	var b *bundle
	var err error
	if digest != "" {
		verified, checkErr := stagePinnedHive(name, digest)
		if checkErr != nil {
			return zero, checkErr
		}
		defer os.Remove(verified.Name())
		b, err = openBundleFile(verified)
		if err != nil {
			verified.Close()
		}
	} else {
		info, statErr := os.Stat(name)
		if statErr != nil {
			return zero, statErr
		}
		if !info.Mode().IsRegular() {
			return zero, errors.New("expected a regular Hive archive or executable")
		}
		b, err = openBundle(name)
	}
	if err != nil {
		return zero, err
	}
	defer b.release()
	if len(b.manifest.Targets) != 1 {
		return zero, errors.New("expected one native target")
	}
	target := &b.manifest.Targets[0]
	// Only recovered Hives wrap a single original executable. Ordinary
	// native Hives have their own contract and files beside the entry.
	if target.Entry == "app" && len(target.Files) == 1 {
		original, err := os.CreateTemp("", ".bee-inspect-native-*")
		if err != nil {
			return zero, err
		}
		defer os.Remove(original.Name())
		defer original.Close()
		if err := verifiedSnapshotExecutable(b, original); err != nil {
			return zero, err
		}
		inner, err := openBundleFile(original)
		if err != nil {
			return zero, err
		}
		defer inner.release()
		return nativeContractReport(inner)
	}
	return nativeContractReport(b)
}

func nativeContractReport(b *bundle) (inspectedNativeContract, error) {
	var zero inspectedNativeContract
	if len(b.manifest.Targets) != 1 {
		return zero, errors.New("expected one native target")
	}
	target := &b.manifest.Targets[0]
	if target.OS != "linux" || (target.Arch != "amd64" && target.Arch != "arm64") {
		return zero, errors.New("expected a native library target")
	}
	switch target.Entry {
	case "app":
		entry := slices.ContainsFunc(target.Files, func(row bundleFile) bool {
			return row.Path == "app" && row.Executable && row.Size > 0
		})
		if !entry || len(target.Args) != 0 {
			return zero, errors.New("expected a native application entry")
		}
	case "@bir":
		// Native executable with a directly embedded Hive.
	default:
		return zero, errors.New("expected a native library target")
	}
	contract, err := readNativeContract(b, target)
	if err != nil {
		return zero, err
	}
	if !utf8.Valid(contract.Examples) {
		return zero, errors.New("invalid UTF-8 in native examples")
	}
	return inspectedNativeContract{b.manifest.Edition, target.OS + "/" + target.Arch, contract.ApplicationSHA256, string(contract.Examples)}, nil
}
