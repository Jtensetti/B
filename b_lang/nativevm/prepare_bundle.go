package main

import (
	"errors"
	"fmt"
	"io"
	"os"
)

const prepareHiveUsage = "bvm prepare [--expect-sha256 HEX] [--no-declared-externals | --allow-requirement REQUIREMENT ...] FILE"

// Prime the verified target while installing a package, without starting it.
func prepareBundle(name string, allowed map[string]bool, digest string) error {
	timing := startHiveTiming()
	if digest != "" {
		info, err := os.Stat(name)
		if err != nil {
			return err
		}
		if !info.Mode().IsRegular() {
			return errors.New("expected a regular Hive archive")
		}
	}
	file, err := os.Open(name)
	if err != nil {
		return err
	}
	defer file.Close()

	var before fileStamp
	if digest != "" {
		info, err := file.Stat()
		if err != nil {
			return err
		}
		before = openedArchiveStamp(file, info)
		if err := verifyFileDigest(file, digest); err != nil {
			return err
		}
		timing.mark("receipt_checked")
	}
	p, _, err := checkedCompactFile(file)
	if err != nil {
		return err
	}
	if p == nil {
		b, err := openBundleFile(file)
		if err != nil {
			return err
		}
		b.timing = timing
		timing.mark("archive_open")
		if digest != "" && before != b.stamp {
			return errors.New("Hive changed during preparation")
		}
		if err := checkExternalRequirements(b.manifest.ExternalRequirements, allowed); err != nil {
			return err
		}
		target, err := b.selectTarget()
		if err != nil {
			return err
		}
		files, err := b.validateFiles(target)
		if err != nil {
			return err
		}
		timing.mark("manifest_check")
		if target.Entry == "@bir" {
			err = b.writeBlob(io.Discard, files[target.Args[0]])
		} else {
			_, _, _, err = b.prepareHostedLaunch(target, files)
		}
		if err != nil {
			return err
		}
	}
	timing.mark("prepare_complete")
	fmt.Printf("Prepared %s\n", name)
	return nil
}
