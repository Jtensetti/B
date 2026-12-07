//go:build !bee_pure_runner

package main

import "os"

func dispatch(exe *os.File, path string) int {
	return dispatchFull(exe, path)
}
