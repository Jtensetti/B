package main

import (
	"crypto/sha256"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"slices"
	"strings"
)

// A check on this host cannot approve an unexecuted target. Require one
// verified target and the same launch contract before running either release.
func checkedReleaseManifest(job hiveStdioInput, candidate bool) (*bundleManifest, error) {
	if job.standalone {
		// Linux closes the writable descriptor before executing this ELF.
		f, err := os.Open(job.private.Name())
		if err != nil {
			return nil, err
		}
		defer f.Close()
		return verifiedNativeSnapshot(f)
	}
	m, _, err := inspectHivePrograms(job.private, true, false, candidate)
	if err != nil {
		return nil, err
	}
	if len(m.Targets) != 1 {
		return nil, errors.New("publication requires a single target")
	}
	return m, nil
}

func publishHiveRelease(jobs []hiveStdioInput, cases []replacementCase, casesSHA, output string,
	engine *os.File, renewable bool, result io.Writer) error {
	before, after := jobs[0], jobs[1]
	if before.standalone != after.standalone || bundlePath(output) == after.standalone {
		return errors.New("publication requires matching delivery kinds and output extension")
	}
	old, err := checkedReleaseManifest(before, false)
	if err != nil {
		return fmt.Errorf("baseline: %w", err)
	}
	next, err := checkedReleaseManifest(after, true)
	if err != nil {
		return fmt.Errorf("candidate: %w", err)
	}
	left, right := old.Targets[0], next.Targets[0]
	if strings.TrimSpace(old.Edition) == "" || old.Edition != next.Edition ||
		!slices.Equal(sortedRequirements(old.ExternalRequirements), sortedRequirements(next.ExternalRequirements)) ||
		left.OS != right.OS || left.Arch != right.Arch || left.Entry != right.Entry || !slices.Equal(left.Args, right.Args) {
		return errors.New("publication requires the same edition, requirements, target and entry command")
	}
	engineSHA, err := publicationEngineDigest(engine)
	if err != nil {
		return err
	}
	receipt := hivePublication{
		Format: publicationFormat, Engine: engineSHA, Baseline: before.digest, Delivery: after.digest,
		Cases: casesSHA, Count: len(cases), Edition: next.Edition, Target: right.OS + "/" + right.Arch,
		Standalone: after.standalone,
	}
	if renewable {
		if err := checkRenewableLauncher(before, old, engine, engineSHA); err != nil {
			return fmt.Errorf("baseline: %w", err)
		}
		if err := checkRenewableLauncher(after, next, engine, engineSHA); err != nil {
			return fmt.Errorf("candidate: %w", err)
		}
		receipt.Format = renewablePublicationFormat
		receipt.Renewal = &renewalEvidence{Launch: launchDigest(next, after.standalone)}
	}
	return replayAndPublishHive(jobs, cases, engine, receipt, output, result)
}

func publicationEngineDigest(engine *os.File) (string, error) {
	info, err := engine.Stat()
	if err != nil {
		return "", err
	}
	hash := sha256.New()
	n, err := io.Copy(hash, io.NewSectionReader(engine, 0, info.Size()))
	if err != nil {
		return "", err
	}
	if n != info.Size() {
		return "", errors.New("engine size changed during publication")
	}
	return fmt.Sprintf("%x", hash.Sum(nil)), nil
}

// The final job is always the new delivery. A renewal has no baseline job.
func replayAndPublishHive(jobs []hiveStdioInput, cases []replacementCase, engine *os.File,
	receipt hivePublication, output string, result io.Writer) error {
	record, err := json.Marshal(receipt)
	if err != nil {
		return err
	}
	if len(record)+1 > maxPublicationReceipt || !receipt.validVersion(len(record)+1) {
		return errors.New("invalid or oversized publication receipt")
	}
	after := jobs[len(jobs)-1]
	if receipt.Renewal != nil {
		if err := replayRenewableHive(jobs, cases, engine, receipt.Engine); err != nil {
			return err
		}
	} else if err := runHiveStdioCases(jobs, cases); err != nil {
		return err
	}

	// Stage on the destination volume only after all checks. Reauthenticate
	// the bytes as copied, never reopen the caller's candidate by its path.
	private, err := os.Open(after.private.Name())
	if err != nil {
		return err
	}
	defer private.Close()
	stage, err := stagePinnedCopy(private, after.digest, false, filepath.Dir(output))
	if err != nil {
		return err
	}
	defer os.Remove(stage.Name())
	defer stage.Close()
	if after.standalone {
		if err := stage.Chmod(0700); err != nil {
			return err
		}
	}
	if err := stage.Sync(); err != nil {
		return err
	}
	if err := stage.Close(); err != nil {
		return err
	}
	// A competing publication or a release replacing the baseline during the
	// replay must fail, even if it appeared after the initial receipt checks.
	if len(jobs) == 2 {
		baseline, err := os.Open(jobs[0].source)
		if err != nil {
			return err
		}
		defer baseline.Close()
		if err := verifyFileDigest(baseline, jobs[0].digest); err != nil {
			return fmt.Errorf("baseline: %w", err)
		}
	}
	if err := os.Link(stage.Name(), output); err != nil {
		return err
	}
	if _, err := result.Write(append(record, '\n')); err != nil {
		return fmt.Errorf("Hive published but receipt could not be written: %w", err)
	}
	return nil
}
