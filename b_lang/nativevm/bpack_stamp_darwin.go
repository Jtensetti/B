package main

import (
	"os"
	"syscall"
)

func cacheStamp(info os.FileInfo) fileStamp {
	s := info.Sys().(*syscall.Stat_t)
	return fileStamp{uint64(s.Dev), uint64(s.Ino), uint64(s.Ctimespec.Sec), uint64(s.Ctimespec.Nsec)}
}
