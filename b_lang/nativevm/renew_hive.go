package main

import (
	"crypto/sha256"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"runtime"
	"slices"
	"strings"
)

const renewHiveUsage = "bvm renew-hive PREVIOUS_SHA=RECEIPT.json NEW_SHA=NEW CASES.json [--cases-sha256 HEX] [--deny-sha256 HEX ...] --publish NEW_PATH"

// Replay only the pinned successor. The trusted previous receipt supplies the
// approval, so no path to a withdrawn engine or program is accepted or needed.
func renewHive(args []string, engine *os.File, result io.Writer) error {
	n := len(args)
	if n < 5 || n%2 == 0 || args[n-2] != "--publish" || args[n-1] == "" || args[2] == "" {
		return errors.New(renewHiveUsage)
	}
	output := args[n-1]
	if err := requireNewHiveOutput(output); err != nil {
		return err
	}
	parent, _, _ := strings.Cut(args[0], "=")
	hash, path, ok := strings.Cut(args[1], "=")
	hash = strings.ToLower(hash)
	if !ok || path == "" || !validHash(hash) {
		return errors.New(renewHiveUsage)
	}
	previous, err := readPublicationData(args[0])
	if err != nil {
		return fmt.Errorf("previous approval: %w", err)
	}
	if previous.Renewal == nil {
		return errors.New("previous approval lacks a launch contract; requires a --for-renewal publication")
	}
	denied := slices.Clone(previous.Renewal.Denied)
	haveCasesPin := false
	for i := 3; i < n-2; i += 2 {
		digest := strings.ToLower(args[i+1])
		if !validHash(digest) {
			return errors.New(renewHiveUsage)
		}
		switch args[i] {
		case "--deny-sha256":
			denied = append(denied, digest)
		case "--cases-sha256":
			if haveCasesPin {
				return errors.New("duplicate cases SHA-256")
			}
			haveCasesPin = true
			if digest != previous.Cases {
				return errors.New("policy cases SHA-256 differs from previous approval")
			}
		default:
			return errors.New(renewHiveUsage)
		}
	}
	cases, err := readReplacementCases(args[2], previous.Cases)
	if err != nil {
		return err
	}
	if previous.Count != len(cases) {
		return errors.New("previous approval case count mismatch")
	}
	engineSHA, err := publicationEngineDigest(engine)
	if err != nil {
		return err
	}
	if engineSHA == previous.Engine && hash == previous.Delivery {
		return errors.New("renewal requires a different Hive or engine")
	}

	// Retire the seed's comparison baseline even if it is offered as the
	// first successor. An engine-only renewal can keep its current archive.
	if previous.Baseline != previous.Delivery {
		denied = append(denied, previous.Baseline)
	}
	if previous.Delivery != hash {
		denied = append(denied, previous.Delivery)
	}
	if previous.Engine != engineSHA {
		denied = append(denied, previous.Engine)
	}
	slices.Sort(denied)
	evidence := &renewalEvidence{
		Launch: previous.Renewal.Launch, Parent: strings.ToLower(parent),
		PreviousEngine: previous.Engine, Denied: slices.Compact(denied),
	}
	if evidence.denies(engineSHA) {
		return errors.New("denied publication engine SHA-256")
	}
	if evidence.denies(hash) {
		return errors.New("denied candidate Hive SHA-256")
	}

	job := hiveStdioInput{label: "candidate", source: path, digest: hash, cleanEnv: true}
	file, err := stagePinnedHive(path, hash)
	if err != nil {
		return fmt.Errorf("candidate: %w", err)
	}
	defer os.Remove(file.Name())
	defer file.Close()
	if err := job.prepare(file); err != nil {
		return fmt.Errorf("candidate: %w", err)
	}
	if previous.Standalone != job.standalone || bundlePath(output) == job.standalone {
		return errors.New("publication requires matching delivery kinds and output extension")
	}
	next, err := checkedReleaseManifest(job, true)
	if err != nil {
		return fmt.Errorf("candidate: %w", err)
	}
	receipt := hivePublication{
		Format: renewablePublicationFormat, Engine: engineSHA, Baseline: previous.Delivery, Delivery: hash,
		Cases: previous.Cases, Count: len(cases), Edition: previous.Edition, Target: previous.Target,
		Standalone: job.standalone, Renewal: evidence,
	}
	if err := receipt.checkManifest(next); err != nil {
		return err
	}
	if err := checkRenewableLauncher(job, next, engine, engineSHA); err != nil {
		return fmt.Errorf("candidate: %w", err)
	}
	return replayAndPublishHive([]hiveStdioInput{job}, cases, engine, receipt, output, result)
}

func replayRenewableHive(jobs []hiveStdioInput, cases []replacementCase, engine *os.File, digest string) error {
	// Linux uses /proc/self/exe. Other systems' installed paths can be
	// replaced during replay, so use a verified private copy on those hosts.
	if runtime.GOOS == "linux" {
		return runHiveStdioCases(jobs, cases)
	}
	dir, err := os.MkdirTemp("", "bee-renewal-engine-")
	if err != nil {
		return err
	}
	defer os.RemoveAll(dir)
	staged, err := stagePinnedCopy(engine, digest, false, dir)
	if err != nil {
		return err
	}
	if err := staged.Close(); err != nil {
		return err
	}
	vm := filepath.Join(dir, "bvm.exe")
	if err := os.Rename(staged.Name(), vm); err != nil {
		return err
	}
	if err := os.Chmod(vm, 0700); err != nil {
		return err
	}
	return runHiveCasesWithEngine(jobs, cases, vm)
}

// A standalone native Hive executes its own launcher. Hosted archives can
// also contain a packed Bee executable, e.g. an executable snapshot or
// a Linux native-provider archive. Check those launchers before any replay.
func checkRenewableLauncher(job hiveStdioInput, manifest *bundleManifest, engine *os.File, digest string) error {
	target := &manifest.Targets[0]
	if !job.standalone && target.Entry == "@bir" {
		return nil
	}
	info, err := engine.Stat()
	if err != nil {
		return err
	}
	if job.standalone {
		f, err := os.Open(job.private.Name())
		if err != nil {
			return err
		}
		defer f.Close()
		return checkNativeLauncher(f, info.Size(), digest)
	}
	archive, err := openBundleFile(job.private)
	if err != nil {
		return err
	}
	files, err := archive.validateFiles(target)
	if err != nil {
		return err
	}
	entry := files[target.Entry]
	if entry.Size < int64(len(magic)) {
		return nil
	}
	stream, err := archive.members["blobs/"+entry.SHA256].Open()
	if err != nil {
		return err
	}
	defer stream.Close()
	// The payload was already verified in checkedReleaseManifest. Stream
	// only the prefix for an entry built with this engine. For a different
	// prefix, inspect the tail to distinguish Bee from an opaque foreign host.
	end := entry.Size - int64(len(magic))
	hash := sha256.New()
	n, err := io.CopyN(hash, stream, min(info.Size(), end))
	if err != nil {
		return err
	}
	if n == info.Size() && fmt.Sprintf("%x", hash.Sum(nil)) == digest {
		return nil
	}
	if _, err := io.CopyN(io.Discard, stream, end-n); err != nil {
		return err
	}
	var tag [len(magic)]byte
	if _, err := io.ReadFull(stream, tag[:]); err != nil {
		return err
	}
	switch string(tag[:]) {
	case magic, nativeHiveTrailer, toolMagic:
		return errors.New("embedded Hive launcher differs from the publication engine")
	}
	return nil
}

func checkNativeLauncher(f *os.File, size int64, digest string) error {
	hash := sha256.New()
	n, err := io.Copy(hash, io.NewSectionReader(f, 0, size))
	if err != nil {
		return err
	}
	var marker [4]byte
	if _, err := f.ReadAt(marker[:], size); err != nil || n != size || string(marker[:]) != "PK\x03\x04" ||
		fmt.Sprintf("%x", hash.Sum(nil)) != digest {
		return errors.New("embedded Hive launcher differs from the publication engine")
	}
	return nil
}
