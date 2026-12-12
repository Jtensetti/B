package main

import (
	"crypto/sha256"
	"errors"
	"fmt"
	"io"
	"os"
	"runtime"
)

const pinnedHiveUsage = "bvm run --expect-sha256 HEX FILE.hive [PROGRAM_ARGS...]"

// Return a private copy whose exact bytes match the caller's receipt.
// The caller owns the returned file and must remove it when finished.
func stagePinnedHive(name, digest string) (*os.File, error) {
	return stagePinnedPath(name, digest, false)
}

func stagePinnedPath(name, digest string, anonymous bool) (*os.File, error) {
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
	return stagePinnedCopy(source, digest, anonymous, "")
}

// Stage and authenticate the opened input, so operators consume the receipt's
// bytes from the same private copy even if the original file later changes.
func stagePinnedFile(source *os.File, digest string) (*os.File, error) {
	return stagePinnedCopy(source, digest, false, "")
}

func stagePinnedCopy(source *os.File, digest string, anonymous bool, dir string) (*os.File, error) {
	info, err := source.Stat()
	if err != nil {
		return nil, err
	}
	if !info.Mode().IsRegular() {
		return nil, errors.New("expected a regular Hive archive")
	}
	stage, err := os.CreateTemp(dir, ".bee-pinned-*.hive")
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
	// On POSIX the open descriptor stays readable after unlink. Hide the
	// empty file before copying so a killed launcher cannot strand its bytes.
	if anonymous {
		if err := os.Remove(stage.Name()); err != nil {
			return nil, err
		}
	}
	section := io.NewSectionReader(source, 0, info.Size())
	var n int64
	var sum []byte
	if info.Size() >= 1<<20 && runtime.GOMAXPROCS(0) > 1 {
		// Copy exactly the authenticated bytes. The two alternating blocks
		// together fit in the largest buffer used by the serial path.
		n, sum, err = streamStored(stage, section, make([]byte, 512<<10))
	} else {
		hash := sha256.New()
		var scratch []byte
		if info.Size() >= 32<<20 {
			scratch = make([]byte, 1<<20)
		}
		n, err = io.CopyBuffer(io.MultiWriter(stage, hash), section, scratch)
		sum = hash.Sum(nil)
	}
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
	if got := fmt.Sprintf("%x", sum); got != digest {
		return nil, fmt.Errorf("Hive SHA-256 mismatch: expected %s, got %s", digest, got)
	}
	verified = true
	return stage, nil
}

func runPinnedHive(name, digest string, extra []string, receipt *hivePublication) (int, error) {
	timing := startHiveTiming()
	anonymous := runtime.GOOS == "linux" || runtime.GOOS == "darwin"
	stage, err := stagePinnedPath(name, digest, anonymous)
	if err != nil {
		return 1, err
	}
	removeStage := func() error {
		if anonymous {
			return nil
		}
		return os.Remove(stage.Name())
	}
	defer removeStage()
	defer stage.Close()
	timing.mark("receipt_checked")

	p, _, err := checkedCompactFile(stage)
	if err != nil {
		return 1, err
	}
	if p != nil {
		if receipt != nil && (p.Edition != receipt.Edition || receipt.Target != "any/any") {
			return 1, errors.New("publication edition or target mismatch")
		}
		if len(extra) != 0 {
			return 1, errors.New("BIR program arguments are unsupported")
		}
		if err := stage.Close(); err != nil {
			return 1, err
		}
		if err := removeStage(); err != nil {
			return 1, err
		}
		execute(p, os.Stdin, os.Stdout)
		return 0, nil
	}
	b, err := openBundleFile(stage)
	if err != nil {
		return 1, err
	}
	if receipt != nil && !receipt.matches(&b.manifest) {
		return 1, errors.New("publication edition or target mismatch")
	}
	// The staged name goes away before launch; don't publish a warm index for it.
	b.stamp = fileStamp{}
	return runOpenedBundle(b, extra, timing, removeStage)
}
