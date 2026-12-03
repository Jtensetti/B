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

const (
	sharingViolation = syscall.Errno(32)
	lockViolation    = syscall.Errno(33)
)

// A filesystem filter or another reader may briefly hold a private cache file
// without delete sharing. Only finish the pending filesystem operation.
func finishCacheOperation(operation func() error) error {
	for attempt := 0; ; attempt++ {
		err := operation()
		if err == nil || attempt == 7 || !(errors.Is(err, syscall.ERROR_ACCESS_DENIED) ||
			errors.Is(err, sharingViolation) || errors.Is(err, lockViolation)) {
			return err
		}
		time.Sleep(min(15*time.Millisecond<<attempt, 250*time.Millisecond))
	}
}

// The cached object stays subject to the same size and digest checks; retry
// opening only transient sharing failures, not ordinary permission errors.
func openVerifiedCacheFile(path string) (*os.File, error) {
	return retryCacheOpen(func() (*os.File, error) { return os.Open(path) })
}

func retryCacheOpen(open func() (*os.File, error)) (*os.File, error) {
	for attempt := 0; ; attempt++ {
		f, err := open()
		if err == nil || attempt == 7 || !(errors.Is(err, sharingViolation) || errors.Is(err, lockViolation)) {
			return f, err
		}
		time.Sleep(min(15*time.Millisecond<<attempt, 250*time.Millisecond))
	}
}
