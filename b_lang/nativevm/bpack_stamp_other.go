//go:build !linux && !darwin && !windows

package main

import "os"

func cacheStamp(info os.FileInfo) fileStamp { return fileStamp{} }
