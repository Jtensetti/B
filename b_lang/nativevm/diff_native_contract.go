package main

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"io"
	"strings"
)

const diffNativeContractUsage = "bvm diff-native-contract [--require-same] --expect-before-sha256 HEX --expect-after-sha256 HEX BEFORE AFTER"

type nativeContractIdentity struct {
	Edition           string `json:"edition"`
	Target            string `json:"target"`
	ApplicationSHA256 string `json:"application_sha256"`
	ExamplesSHA256    string `json:"examples_sha256"`
}

func nativeContractIdentityOf(c inspectedNativeContract) nativeContractIdentity {
	digest := sha256.Sum256([]byte(c.Examples))
	return nativeContractIdentity{c.Edition, c.Target, c.ApplicationSHA256, hex.EncodeToString(digest[:])}
}

// Report equality of the sealed inputs, not behavior equivalence or author trust.
func diffNativeContract(args []string, out io.Writer) (int, error) {
	requireSame := len(args) > 0 && args[0] == "--require-same"
	if requireSame {
		args = args[1:]
	}
	if len(args) != 6 || args[0] != "--expect-before-sha256" || args[2] != "--expect-after-sha256" {
		return 1, fmt.Errorf("E_USAGE: %s", diffNativeContractUsage)
	}
	beforeSHA, afterSHA := strings.ToLower(args[1]), strings.ToLower(args[3])
	if !validHash(beforeSHA) || !validHash(afterSHA) {
		return 1, fmt.Errorf("E_USAGE: %s", diffNativeContractUsage)
	}
	before, err := loadNativeContract(args[4], beforeSHA)
	if err != nil {
		return 1, fmt.Errorf("E_NATIVE_CONTRACT: before: %w", err)
	}
	after, err := loadNativeContract(args[5], afterSHA)
	if err != nil {
		return 1, fmt.Errorf("E_NATIVE_CONTRACT: after: %w", err)
	}
	same := before == after
	if err := json.NewEncoder(out).Encode(struct {
		SameSealedContract bool                   `json:"same_sealed_contract"`
		Before             nativeContractIdentity `json:"before"`
		After              nativeContractIdentity `json:"after"`
	}{same, nativeContractIdentityOf(before), nativeContractIdentityOf(after)}); err != nil {
		return 1, err
	}
	if requireSame && !same {
		return 3, nil // Receipts valid; the policy check found a change.
	}
	return 0, nil
}
