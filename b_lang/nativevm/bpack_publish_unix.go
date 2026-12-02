//go:build !windows

package main

import "os"

func publishTargetDirectory(stage, final string) error { return os.Rename(stage, final) }
