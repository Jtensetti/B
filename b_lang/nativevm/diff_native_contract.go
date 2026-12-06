package main

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"io"
	"strings"
)

const diffNativeContractUsage = "bvm diff-native-contract [--require-same] [--show-example-lines] [--target linux/ARCH] --expect-before-sha256 HEX --expect-after-sha256 HEX BEFORE AFTER"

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

type nativeExampleLine struct {
	Line int    `json:"line"`
	Text string `json:"text"`
}

type nativeExampleDelta struct {
	BytesChanged bool                `json:"bytes_changed"`
	Added        []nativeExampleLine `json:"added"`
	Removed      []nativeExampleLine `json:"removed"`
}

func diffNativeExampleLines(before, after string) nativeExampleDelta {
	lines := func(text string) []string {
		if text == "" {
			return nil
		}
		return strings.Split(strings.TrimSuffix(text, "\n"), "\n")
	}
	unmatched := func(from, against []string) []nativeExampleLine {
		remaining := map[string]int{}
		for _, line := range against {
			remaining[line]++
		}
		result := []nativeExampleLine{}
		for i, line := range from {
			if remaining[line] > 0 {
				remaining[line]--
			} else {
				result = append(result, nativeExampleLine{i + 1, line})
			}
		}
		return result
	}
	oldLines, newLines := lines(before), lines(after)
	return nativeExampleDelta{
		BytesChanged: before != after,
		Added:        unmatched(newLines, oldLines),
		Removed:      unmatched(oldLines, newLines),
	}
}

// Report equality of the sealed inputs, not behavior equivalence or author trust.
func diffNativeContract(args []string, out io.Writer) (int, error) {
	var requireSame, showExampleLines bool
	var platform string
	for len(args) > 0 {
		switch {
		case args[0] == "--require-same" && !requireSame:
			requireSame = true
		case args[0] == "--show-example-lines" && !showExampleLines:
			showExampleLines = true
		case args[0] == "--target" && platform == "" && len(args) > 1:
			platform = args[1]
			if platform != "linux/amd64" && platform != "linux/arm64" {
				return 1, fmt.Errorf("E_USAGE: %s", diffNativeContractUsage)
			}
			args = args[1:]
		default:
			goto parsed
		}
		args = args[1:]
	}
parsed:
	if len(args) != 6 || args[0] != "--expect-before-sha256" || args[2] != "--expect-after-sha256" {
		return 1, fmt.Errorf("E_USAGE: %s", diffNativeContractUsage)
	}
	beforeSHA, afterSHA := strings.ToLower(args[1]), strings.ToLower(args[3])
	if !validHash(beforeSHA) || !validHash(afterSHA) {
		return 1, fmt.Errorf("E_USAGE: %s", diffNativeContractUsage)
	}
	before, err := loadNativeContractTarget(args[4], beforeSHA, platform)
	if err != nil {
		return 1, fmt.Errorf("E_NATIVE_CONTRACT: before: %w", err)
	}
	after, err := loadNativeContractTarget(args[5], afterSHA, platform)
	if err != nil {
		return 1, fmt.Errorf("E_NATIVE_CONTRACT: after: %w", err)
	}
	same := before == after
	report := struct {
		SameSealedContract bool                   `json:"same_sealed_contract"`
		Before             nativeContractIdentity `json:"before"`
		After              nativeContractIdentity `json:"after"`
		ExampleLines       *nativeExampleDelta    `json:"example_lines,omitempty"`
	}{
		SameSealedContract: same,
		Before:             nativeContractIdentityOf(before),
		After:              nativeContractIdentityOf(after),
	}
	if showExampleLines {
		delta := diffNativeExampleLines(before.Examples, after.Examples)
		report.ExampleLines = &delta
	}
	if err := json.NewEncoder(out).Encode(report); err != nil {
		return 1, err
	}
	if requireSame && !same {
		return 3, nil // Receipts valid; the policy check found a change.
	}
	return 0, nil
}
