//go:build bee_native_cabi && linux && (amd64 || arm64) && cgo

package main

import (
	"bytes"
	"crypto/sha256"
	"fmt"
	"strings"
	"testing"
)

func TestNativeExampleSharesImmutableVerifiedBytes(t *testing.T) {
	payload := []byte("a local fixture, not an actual library")
	hash := fmt.Sprintf("%x", sha256.Sum256(payload))
	names, fds := exampleSealedFiles(map[string][]byte{"native-libraries/" + hash + ".so": payload})
	if len(fds) == 0 {
		t.Skip("host has no executable sealed memfd support")
	}
	defer fds[0].Close()
	if len(names) != 1 || names[0] != hash {
		t.Fatalf("unexpected descriptor map: %v", names)
	}
	if _, err := fds[0].WriteAt([]byte("X"), 0); err == nil {
		t.Fatal("sealed example bytes could be changed")
	}
	got := make([]byte, len(payload))
	if _, err := fds[0].ReadAt(got, 0); err != nil || !bytes.Equal(got, payload) {
		t.Fatalf("staged bytes differ: %q, %v", got, err)
	}
}

func TestNativeExampleRejectsMismatchedCapturedDigest(t *testing.T) {
	defer func() {
		r, ok := recover().(fault)
		if !ok || !strings.Contains(r.msg, "digest mismatch") {
			t.Fatalf("wanted a captured digest failure, got %v", r)
		}
	}()
	exampleSealedFiles(map[string][]byte{"native-libraries/" + strings.Repeat("0", 64) + ".so": []byte("wrong")})
}
