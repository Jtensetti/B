//go:build !windows

package main

func finishCacheOperation(operation func() error) error { return operation() }
