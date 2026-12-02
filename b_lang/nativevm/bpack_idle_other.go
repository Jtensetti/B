//go:build !windows && !unix

package main

import "runtime/debug"

func releaseWaitingMemory() {
	debug.FreeOSMemory()
}
