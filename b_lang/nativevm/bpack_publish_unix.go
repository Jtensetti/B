//go:build !windows

package main

import "os"

func finishCacheOperation(operation func() error) error { return operation() }

func openVerifiedCacheFile(path string) (*os.File, error) { return os.Open(path) }
