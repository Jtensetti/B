package main

import (
	"crypto/sha256"
	"fmt"
	"os"
	"path/filepath"
	"testing"
)

func TestHiveStdioRejectsAmbiguousOrNonProgramErrors(t *testing.T) {
	file := filepath.Join(t.TempDir(), "cases.json")
	for _, fields := range []string{
		`"stderr":null`,
		`"stderr":""`,
		`"stderr":"E_CONTRACT: invalid"`,
		`"stderr":"E_ASSERT: failed\nextra\n"`,
		`"stderr":"E_BPACK: Hive SHA-256 mismatch\n"`,
		`"stderr":"E_IO: unavailable\n"`,
		`"stderr":"E_TYPE: expected Int\n","std\u0065rr":"E_VALUE: invalid Int\n"`,
		`"STDERR":"E_DIV_ZERO: division by zero\n"`,
		`"stdout":"ignored"`,
	} {
		raw := []byte(`[{"stdin":"","stdout":"",` + fields + `}]`)
		if err := os.WriteFile(file, raw, 0600); err != nil {
			t.Fatal(err)
		}
		if _, err := readReplacementCases(file, fmt.Sprintf("%x", sha256.Sum256(raw))); err == nil {
			t.Errorf("accepted %s", raw)
		}
	}
}
