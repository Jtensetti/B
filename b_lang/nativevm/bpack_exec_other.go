//go:build !unix

package main

import (
	"os"
	"os/exec"
)

func launchBundleEntry(entry string, args, env []string) (int, error) {
	cmd := exec.Command(entry, args...)
	cmd.Env = env
	cmd.Stdin, cmd.Stdout, cmd.Stderr = os.Stdin, os.Stdout, os.Stderr
	if err := cmd.Run(); err != nil {
		if e, ok := err.(*exec.ExitError); ok {
			return e.ExitCode(), nil
		}
		return 1, err
	}
	return 0, nil
}
