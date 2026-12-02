//go:build !windows && !darwin && !dragonfly && !freebsd && !illumos && !linux && !netbsd && !openbsd

package main

import "os"

// Outside the native delivery matrix, retain the original atomic rename fallback.
func lockTargetFile(*os.File) error { return nil }
