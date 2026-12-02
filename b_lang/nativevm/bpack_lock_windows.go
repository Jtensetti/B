//go:build windows

package main

import (
	"errors"
	"os"
	"syscall"
	"time"
	"unsafe"
)

var targetLockFileEx = syscall.NewLazyDLL("kernel32.dll").NewProc("LockFileEx")

func lockTargetFile(file *os.File) error {
	const exclusive = 2
	var offset syscall.Overlapped
	ok, _, err := targetLockFileEx.Call(file.Fd(), exclusive, 0, 1, 0, uintptr(unsafe.Pointer(&offset)))
	if ok == 0 {
		return err
	}
	return nil
}

// A filesystem filter or background scanner can briefly deny a directory rename
// even while we own the target lock. Retry only the atomic publication of the
// already verified staging tree. The program itself has not started yet.
func publishTargetDirectory(stage, final string) error {
	const sharingViolation = syscall.Errno(32)
	const lockViolation = syscall.Errno(33)
	for attempt := 0; ; attempt++ {
		err := os.Rename(stage, final)
		if err == nil || attempt == 7 || !(errors.Is(err, syscall.ERROR_ACCESS_DENIED) ||
			errors.Is(err, sharingViolation) || errors.Is(err, lockViolation)) {
			return err
		}
		if _, statErr := os.Lstat(final); statErr == nil {
			return err // The common publication path validates an existing winner.
		}
		time.Sleep(min(15*time.Millisecond<<attempt, 250*time.Millisecond))
	}
}
