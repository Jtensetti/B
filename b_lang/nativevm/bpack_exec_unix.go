//go:build unix

package main

import "syscall"

func launchBundleEntry(entry string, args, env []string, timing *hiveTiming) (int, error) {
	return 1, syscall.Exec(entry, append([]string{entry}, args...), env)
}
