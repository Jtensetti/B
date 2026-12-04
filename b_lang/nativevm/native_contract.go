//go:build bee_native_cabi && linux && (amd64 || arm64) && cgo

package main

import (
	"bytes"
	"encoding/json"
	"io"
	"os"
)

const nativeContractPath = "native-contract/v1.json"

type nativeContract struct {
	SourceSHA256 string `json:"source_sha256"`
	Examples     []byte `json:"examples"`
}

func nativeBaseline(path string) nativeContract {
	info, err := os.Stat(path)
	if err != nil || !info.Mode().IsRegular() {
		fail("E_NATIVE_BASELINE: expected an existing Hive or standalone file: %s", path)
	}
	bundle, err := openBundle(path)
	if err != nil {
		fail("E_NATIVE_BASELINE: %v", err)
	}
	defer bundle.release()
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
		!validHash(contract.SourceSHA256) || len(contract.Examples) == 0 || len(contract.Examples) > maxNativeExamplesBytes {
		fail("E_NATIVE_BASELINE: invalid native contract")
	}
	if err := bundle.release(); err != nil {
		fail("E_NATIVE_BASELINE: %v", err)
	}
	return contract
}
