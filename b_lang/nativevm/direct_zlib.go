//go:build bee_experiment_zlib && linux && cgo

package main

/*
#cgo LDFLAGS: -ldl
#include "direct_zlib_loader.h"
*/
import "C"

import (
	"math/big"
	"os"
	"path/filepath"
	"runtime"
	"sync"
	"unsafe"
)

var directZlib sync.Once
var directCRC C.crc32_fn

const experimentCRC = "experiment_zlib_crc32"

func init() {
	wordArity[experimentCRC] = arity{1, 1}
}

func experimentalWord(name string, args []any) (any, bool) {
	if name == experimentCRC {
		return zlibCRC(args[0]), true
	}
	return nil, false
}

func zlibCRC(input any) *big.Int {
	s, ok := input.(string)
	if !ok {
		fail("E_TYPE: zlib fixture accepts Text")
	}
	directZlib.Do(func() {
		exe, err := os.Executable()
		if err != nil {
			fail("E_ZLIB: %v", err)
		}
		// Never consult PATH or fall back to a system zlib.
		path := C.CString(filepath.Join(filepath.Dir(exe), "libz.so.1"))
		defer C.free(unsafe.Pointer(path))
		directCRC = C.bee_open_crc(path)
	})
	if directCRC == nil {
		fail("E_ZLIB: expected crc32_z in the libz.so.1 next to this executable")
	}
	crc := C.bee_crc(directCRC, (*C.uchar)(unsafe.Pointer(unsafe.StringData(s))), C.size_t(len(s)))
	runtime.KeepAlive(s)
	return new(big.Int).SetUint64(uint64(crc))
}
