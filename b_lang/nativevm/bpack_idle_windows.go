package main

import (
	"runtime/debug"
	"syscall"
)

var setProcessWorkingSetSize = syscall.NewLazyDLL("kernel32.dll").NewProc("SetProcessWorkingSetSize")

func releaseWaitingMemory() {
	debug.FreeOSMemory()
	// The verified program now runs in its own process. The launcher will
	// only wait for its exit. Let Windows reclaim its idle resident pages.
	process, err := syscall.GetCurrentProcess()
	if err == nil {
		setProcessWorkingSetSize.Call(uintptr(process), ^uintptr(0), ^uintptr(0))
	}
}
