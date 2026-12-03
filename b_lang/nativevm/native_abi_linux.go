//go:build bee_native_cabi && linux && amd64 && cgo

package main

/*
#cgo LDFLAGS: -ldl
#include <dlfcn.h>
#include <stdint.h>
#include <stdlib.h>

static unsigned long bee_z_u64(void *fn) { return ((unsigned long (*)(void))fn)(); }

static int32_t bee_i32_i32(void *fn, int32_t a) {
    return ((int32_t (*)(int32_t))fn)(a);
}
static int32_t bee_i32_i32_i32(void *fn, int32_t a, int32_t b) {
    return ((int32_t (*)(int32_t, int32_t))fn)(a,b);
}
static double bee_f64_f64(void *fn, double a) {
    return ((double (*)(double))fn)(a);
}
static double bee_f64_f64_f64(void *fn, double a, double b) {
    return ((double (*)(double, double))fn)(a,b);
}
*/
import "C"

import (
	"crypto/sha256"
	"fmt"
	"io"
	"math"
	"math/big"
	"os"
	"path/filepath"
	"sync"
	"unsafe"
)

var nativeHandles = struct {
	sync.Mutex
	handles map[string]unsafe.Pointer
	symbols map[[2]string]unsafe.Pointer
}{handles: map[string]unsafe.Pointer{}, symbols: map[[2]string]unsafe.Pointer{}}

func loadNativeSymbol(hash, symbol string) unsafe.Pointer {
	nativeHandles.Lock()
	defer nativeHandles.Unlock()
	key := [2]string{hash, symbol}
	if fn := nativeHandles.symbols[key]; fn != nil {
		return fn
	}
	handle := nativeHandles.handles[hash]
	if handle == nil {
		exe, err := os.Executable()
		if err != nil {
			fail("E_NATIVE_ABI: %v", err)
		}
		file, err := os.Open(filepath.Join(filepath.Dir(exe), "native-libraries", hash+".so"))
		if err != nil {
			fail("E_NATIVE_ABI: bundled library %s is missing", hash)
		}
		defer func() {
			if file != nil {
				file.Close()
			}
		}()
		digest := sha256.New()
		n, err := io.Copy(digest, io.LimitReader(file, maxNativeInput+1))
		if err != nil || n > maxNativeInput || fmt.Sprintf("%x", digest.Sum(nil)) != hash {
			fail("E_NATIVE_ABI: bundled library digest mismatch")
		}
		// Keep the descriptor open for the entire loaded lifetime: the dynamic
		// loader may remember the textual path /proc/self/fd/N.
		path := C.CString(fmt.Sprintf("/proc/self/fd/%d", file.Fd()))
		handle = C.dlopen(path, C.RTLD_NOW|C.RTLD_LOCAL)
		C.free(unsafe.Pointer(path))
		if handle == nil {
			fail("E_NATIVE_ABI: bundled library failed to load on this system ABI")
		}
		retainedNativeFiles = append(retainedNativeFiles, file)
		// The retained duplicate would not preserve the path's FD number.
		file = nil
		nativeHandles.handles[hash] = handle
	}
	name := C.CString(symbol)
	defer C.free(unsafe.Pointer(name))
	fn := C.dlsym(handle, name)
	if fn == nil {
		fail("E_NATIVE_ABI: bundled library has no symbol %s", symbol)
	}
	nativeHandles.symbols[key] = fn
	return fn
}

var retainedNativeFiles []*os.File

func nativeI32(value any) C.int32_t {
	v, ok := value.(*big.Int)
	if !ok || !v.IsInt64() || v.Int64() < math.MinInt32 || v.Int64() > math.MaxInt32 {
		fail("E_NATIVE_ABI: argument does not fit i32")
	}
	return C.int32_t(v.Int64())
}

func invokeNativeCall(e *expr, args []any) any {
	call := nativeCall(e)
	var a, b C.int32_t
	var x, y C.double
	switch call.kind {
	case "i32":
		a = nativeI32(args[0])
		if len(args) == 2 {
			b = nativeI32(args[1])
		}
	case "f64":
		x = C.double(num(args[0]))
		if len(args) == 2 {
			y = C.double(num(args[1]))
		}
	}
	fn := loadNativeSymbol(call.hash, call.symbol)
	if call.kind == "u64" {
		return new(big.Int).SetUint64(uint64(C.bee_z_u64(fn)))
	}
	if call.kind == "i32" {
		if len(args) == 1 {
			return big.NewInt(int64(C.bee_i32_i32(fn, a)))
		}
		return big.NewInt(int64(C.bee_i32_i32_i32(fn, a, b)))
	}
	if len(args) == 1 {
		return float64(C.bee_f64_f64(fn, x))
	}
	return float64(C.bee_f64_f64_f64(fn, x, y))
}
