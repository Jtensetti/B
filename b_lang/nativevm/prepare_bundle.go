package main

import (
	"fmt"
	"io"
)

// Prime the verified target while installing a package, without starting it.
func prepareBundle(name string) error {
	p, _, err := readCompact(name)
	if err != nil {
		return err
	}
	if p == nil {
		b, err := openBundle(name)
		if err != nil {
			return err
		}
		defer b.release()
		target, err := b.selectTarget()
		if err != nil {
			return err
		}
		files, err := b.validateFiles(target)
		if err != nil {
			return err
		}
		if target.Entry == "@bir" {
			err = b.writeBlob(io.Discard, files[target.Args[0]])
		} else {
			_, _, _, err = b.prepareHostedLaunch(target, files)
		}
		if err != nil {
			return err
		}
	}
	fmt.Printf("Prepared %s\n", name)
	return nil
}
