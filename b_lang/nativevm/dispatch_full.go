//go:build !bee_pure_runner && !bee_toolchain_v2

package main

import "os"

func dispatch(exe *os.File) int {
	return dispatchFull(exe)
}
