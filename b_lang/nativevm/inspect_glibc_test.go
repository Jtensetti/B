package main

import (
	"slices"
	"testing"
)

func TestGLIBCSymbolVersionIsNumeric(t *testing.T) {
	old, ok := parseGLIBCVersion("2.9")
	next, okNext := parseGLIBCVersion("2.34")
	if !ok || !okNext || slices.Compare(old[:], next[:]) >= 0 {
		t.Fatal("expected numeric ordering")
	}
	point, ok := parseGLIBCVersion("2.2.5")
	if !ok || point.String() != "2.2.5" {
		t.Fatal("expected three-part version")
	}
	for _, invalid := range []string{"2", "2..1", "2.01", "-2.3", "2.+31", "2.3.4.5", "2.4294967296", "PRIVATE"} {
		if _, ok := parseGLIBCVersion(invalid); ok {
			t.Fatalf("unexpected valid version %q", invalid)
		}
	}
}
