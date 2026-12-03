package main

import (
	"os"
	"path/filepath"
	"runtime"
	"strings"
	"testing"
)

func TestVerifyRequiresCurrentTargetOnlyWhenRequested(t *testing.T) {
	wrong := writeTestBundle(t, []byte("valid foreign payload"), "other-platform", "bin/start")
	if err := inspectBundle(wrong, true, false, nil); err != nil {
		t.Fatalf("archive integrity check must remain platform independent: %v", err)
	}
	if err := inspectBundle(wrong, true, true, nil); err == nil ||
		!strings.Contains(err.Error(), "no bpack target for "+runtime.GOOS+"/"+runtime.GOARCH) {
		t.Fatalf("expected a missing deployment target error, got %v", err)
	}
	right := writeTestBundle(t, []byte("valid local payload"), runtime.GOOS, "bin/start")
	if err := inspectBundle(right, true, true, nil); err != nil {
		t.Fatal(err)
	}
}

func TestVerifyCurrentTargetAcceptsPortableHive(t *testing.T) {
	for _, compact := range []bool{false, true} {
		raw, err := pureBundle([]byte(`{"schema":"bir","version":1,"language_edition":"0.38","statements":[]}`), "0.38", compact, nil)
		if err != nil {
			t.Fatal(err)
		}
		file := filepath.Join(t.TempDir(), "portable.hive")
		if err := os.WriteFile(file, raw, 0600); err != nil {
			t.Fatal(err)
		}
		if err := inspectBundle(file, true, true, map[string]bool{}); err != nil {
			t.Fatalf("compact=%t: %v", compact, err)
		}
	}
}
