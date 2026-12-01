//go:build !linux && !darwin

package main

import "os"

func cacheStamp(info os.FileInfo) fileStamp { return fileStamp{} }
