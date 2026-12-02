//go:build !bpack_static_zstd || !cgo

package main

import (
	"archive/zip"
	"errors"
	"os"
)

const nativeZstdAvailable = false

func (b *bundle) writeNativeZstd(*os.File, bundleFile, *zip.File) error {
	return errors.New("static Zstandard decoder was not built")
}
