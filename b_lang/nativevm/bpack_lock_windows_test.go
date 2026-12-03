package main

import (
	"crypto/sha256"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"syscall"
	"testing"
	"time"
)

func TestVerifiedCacheFileSurvivesTransientSharingViolation(t *testing.T) {
	path := filepath.Join(t.TempDir(), "object")
	data := []byte("pinned object")
	if err := os.WriteFile(path, data, 0600); err != nil {
		t.Fatal(err)
	}
	name, err := syscall.UTF16PtrFromString(path)
	if err != nil {
		t.Fatal(err)
	}
	handle, err := syscall.CreateFile(name, syscall.GENERIC_READ, 0, nil, syscall.OPEN_EXISTING, syscall.FILE_ATTRIBUTE_NORMAL, 0)
	if err != nil {
		t.Fatal(err)
	}
	f, err := os.Open(path)
	if f != nil {
		f.Close()
	}
	if !errors.Is(err, sharingViolation) {
		syscall.CloseHandle(handle)
		t.Fatalf("expected exclusive handle to deny another open: %v", err)
	}
	closed := make(chan error, 1)
	timer := time.AfterFunc(50*time.Millisecond, func() { closed <- syscall.CloseHandle(handle) })
	defer timer.Stop()
	spec := bundleFile{Size: int64(len(data)), SHA256: fmt.Sprintf("%x", sha256.Sum256(data))}
	ok, verifyErr := fileDigestOK(path, spec)
	if err := <-closed; err != nil {
		t.Fatal(err)
	}
	if verifyErr != nil || !ok {
		t.Fatalf("verified object unavailable after the handle closed: %t, %v", ok, verifyErr)
	}
	spec.SHA256 = fmt.Sprintf("%064d", 0)
	if ok, err := fileDigestOK(path, spec); err != nil || ok {
		t.Fatalf("the sharing retry did not preserve digest checking: %t, %v", ok, err)
	}
}
