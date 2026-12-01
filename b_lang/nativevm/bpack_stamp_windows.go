package main

import (
	"os"
	"syscall"
)

// Windows has no inode change time in a directory listing. Creation time,
// last write time, size and attributes still change when a cached file is
// replaced, rewritten or made writable, and a directory's last write time
// changes when an entry is added or removed.
func cacheStamp(info os.FileInfo) fileStamp {
	d, ok := info.Sys().(*syscall.Win32FileAttributeData)
	if !ok {
		return fileStamp{}
	}
	return fileStamp{
		uint64(d.CreationTime.HighDateTime)<<32 | uint64(d.CreationTime.LowDateTime),
		uint64(d.LastWriteTime.HighDateTime)<<32 | uint64(d.LastWriteTime.LowDateTime),
		uint64(d.FileSizeHigh)<<32 | uint64(d.FileSizeLow),
		uint64(d.FileAttributes),
	}
}
