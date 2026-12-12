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
func checkedReleaseManifest(job hiveStdioInput) (*bundleManifest, error) {
	if job.standalone {
		// Linux closes the writable descriptor before executing this ELF.
		f, err := os.Open(job.private.Name())
		if err != nil {
			return nil, err
		}
		defer f.Close()
		return verifiedNativeSnapshot(f)
	}
	m, _, err := inspectOpenedHive(job.private, true, false)
	if err != nil {
		return nil, err
	}
	if len(m.Targets) != 1 {
		return nil, errors.New("publication requires a single target")
	}
	return m, nil
}

func publishHiveRelease(jobs []hiveStdioInput, cases []replacementCase, casesSHA, output string,
	engine *os.File, result io.Writer) error {
	before, after := jobs[0], jobs[1]
	if before.standalone != after.standalone || bundlePath(output) == after.standalone {
		return errors.New("publication requires matching delivery kinds and output extension")
	}
	old, err := checkedReleaseManifest(before)
	if err != nil {
		return fmt.Errorf("baseline: %w", err)
	}
	next, err := checkedReleaseManifest(after)
	if err != nil {
		return fmt.Errorf("candidate: %w", err)
	}
	left, right := old.Targets[0], next.Targets[0]
	if strings.TrimSpace(old.Edition) == "" || old.Edition != next.Edition ||
		!slices.Equal(sortedRequirements(old.ExternalRequirements), sortedRequirements(next.ExternalRequirements)) ||
		left.OS != right.OS || left.Arch != right.Arch || left.Entry != right.Entry || !slices.Equal(left.Args, right.Args) {
		return errors.New("publication requires the same edition, requirements, target and entry command")
	}
	if err := runHiveStdioCases(jobs, cases); err != nil {
		return err
	}

	// Hash the engine used for this check as well as both delivery receipts.
	info, err := engine.Stat()
	if err != nil {
		return err
	}
	hash := sha256.New()
	n, err := io.Copy(hash, io.NewSectionReader(engine, 0, info.Size()))
	if err != nil {
		return err
	}
	if n != info.Size() {
		return errors.New("engine size changed during publication")
	}
	receipt := struct {
		Format     string `json:"format"`
		Engine     string `json:"engine_sha256"`
		Baseline   string `json:"baseline_sha256"`
		Delivery   string `json:"hive_sha256"`
		Cases      string `json:"cases_file_sha256"`
		Count      int    `json:"case_count"`
		Edition    string `json:"edition"`
		Target     string `json:"target"`
		Standalone bool   `json:"standalone"`
	}{"bee-hive-publication-v1", fmt.Sprintf("%x", hash.Sum(nil)), before.digest, after.digest, casesSHA,
		len(cases), next.Edition, right.OS + "/" + right.Arch, after.standalone}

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
	baseline, err := os.Open(before.source)
	if err != nil {
		return err
	}
	defer baseline.Close()
	if err := verifyFileDigest(baseline, before.digest); err != nil {
		return fmt.Errorf("baseline: %w", err)
	}
	if err := os.Link(stage.Name(), output); err != nil {
		return err
	}
	if err := json.NewEncoder(result).Encode(receipt); err != nil {
		return fmt.Errorf("Hive published but receipt could not be written: %w", err)
	}
	return nil
}
