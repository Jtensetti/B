package main

import (
	"errors"
	"os"
	"path/filepath"
	"syscall"
	"testing"
)

func TestVerifiedCacheFileSurvivesTransientSharingViolation(t *testing.T) {
	path := filepath.Join(t.TempDir(), "object")
	if err := os.WriteFile(path, []byte("pinned object"), 0600); err != nil {
		t.Fatal(err)
	}
	attempts := 0
	file, err := retryCacheOpen(func() (*os.File, error) {
		attempts++
		switch attempts {
		case 1:
			return nil, &os.PathError{Op: "open", Path: path, Err: sharingViolation}
		case 2:
			return nil, &os.PathError{Op: "open", Path: path, Err: lockViolation}
		default:
			return os.Open(path)
		}
	})
	if file != nil {
		defer file.Close()
	}
	if file == nil || err != nil || attempts != 3 {
		t.Fatalf("transient lock was not retried: file=%v, attempts=%d, error=%v", file, attempts, err)
	}
	attempts = 0
	_, err = retryCacheOpen(func() (*os.File, error) {
		attempts++
		return nil, &os.PathError{Op: "open", Path: path, Err: syscall.ERROR_ACCESS_DENIED}
	})
	if !errors.Is(err, syscall.ERROR_ACCESS_DENIED) || attempts != 1 {
		t.Fatalf("ordinary permission denial was retried: attempts=%d, error=%v", attempts, err)
	}
}
