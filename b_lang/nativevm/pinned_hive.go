package main

import (
	"crypto/sha256"
	"errors"
	"fmt"
	"io"
	"os"
)

const pinnedHiveUsage = "bvm run --expect-sha256 HEX FILE.hive [PROGRAM_ARGS...]"

// Return a private copy whose exact bytes match the caller's receipt.
// The caller owns the returned file and must remove it when finished.
func stagePinnedHive(name, digest string) (*os.File, error) {
	info, err := os.Stat(name)
	if err != nil {
		return nil, err
	}
	if !info.Mode().IsRegular() {
		return nil, errors.New("expected a regular Hive archive")
	}
	source, err := os.Open(name)
	if err != nil {
		return nil, err
	}
	defer source.Close()
	return stagePinnedFile(source, digest)
}

// Stage and authenticate the opened input, so operators consume the receipt's
// bytes from the same private copy even if the original file later changes.
func stagePinnedFile(source *os.File, digest string) (*os.File, error) {
	info, err := source.Stat()
	if err != nil {
		return nil, err
	}
	if !info.Mode().IsRegular() {
		return nil, errors.New("expected a regular Hive archive")
	}
	stage, err := os.CreateTemp("", ".bee-pinned-*.hive")
	if err != nil {
		return nil, err
	}
	verified := false
	defer func() {
		if !verified {
			stage.Close()
			os.Remove(stage.Name())
		}
	}()
	hash := sha256.New()
	// Reduce syscalls for large receipts while hashing the exact staged
	// bytes in the same pass. Small archives keep the standard buffer.
	var scratch []byte
	if info.Size() >= 32<<20 {
		scratch = make([]byte, 1<<20)
	}
	n, err := io.CopyBuffer(io.MultiWriter(stage, hash), io.NewSectionReader(source, 0, info.Size()), scratch)
	if err != nil {
		return nil, err
	}
	after, err := source.Stat()
	if err != nil {
		return nil, err
	}
	if n != info.Size() || n != after.Size() {
		return nil, errors.New("Hive size changed during verification")
	}
	if got := fmt.Sprintf("%x", hash.Sum(nil)); got != digest {
		return nil, fmt.Errorf("Hive SHA-256 mismatch: expected %s, got %s", digest, got)
	}
	verified = true
	return stage, nil
}

func runPinnedHive(name, digest string, extra []string) (int, error) {
	timing := startHiveTiming()
	stage, err := stagePinnedHive(name, digest)
	if err != nil {
		return 1, err
	}
	defer os.Remove(stage.Name())
	defer stage.Close()
	timing.mark("receipt_checked")

	p, _, err := checkedCompactFile(stage)
	if err != nil {
		return 1, err
	}
	if p != nil {
		if len(extra) != 0 {
			return 1, errors.New("BIR program arguments are unsupported")
		}
		if err := stage.Close(); err != nil {
			return 1, err
		}
		if err := os.Remove(stage.Name()); err != nil {
			return 1, err
		}
		execute(p, os.Stdin, os.Stdout)
		return 0, nil
	}
	b, err := openBundleFile(stage)
	if err != nil {
		return 1, err
	}
	// The staged name goes away before launch; don't publish a warm index for it.
	b.stamp = fileStamp{}
	return runOpenedBundle(b, extra, timing, func() error { return os.Remove(stage.Name()) })
}
