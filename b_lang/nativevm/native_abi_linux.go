//go:build bee_native_cabi && linux && (amd64 || arm64) && cgo

package main

/*
#cgo LDFLAGS: -ldl
#define _GNU_SOURCE
#include <dlfcn.h>
#include <link.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

static void *bee_namespace_load(const char *file, Lmid_t *ns) {
    void *handle = dlmopen(*ns, file, RTLD_NOW | RTLD_LOCAL);
    if (!handle) return NULL;
    if (*ns == LM_ID_NEWLM && dlinfo(handle, RTLD_DI_LMID, ns) != 0) {
        dlclose(handle);
        return NULL;
    }
    return handle;
}

static unsigned long bee_z_u64(void *fn) { return ((unsigned long (*)(void))fn)(); }

static unsigned long bee_u64_buffer(void *fn, unsigned long seed, const unsigned char *data, size_t size) {
    // An empty Bee buffer is length zero, not a null API sentinel.
    static const unsigned char empty = 0;
    return ((unsigned long (*)(unsigned long, const unsigned char *, size_t))fn)
        (seed, size ? data : &empty, size);
}

static uint64_t bee_u64_seed_last_buffer(void *fn, uint64_t seed, const void *data, size_t size) {
    static const unsigned char empty = 0;
    return ((uint64_t (*)(const void *, size_t, uint64_t))fn)(size ? data : &empty, size, seed);
}

static size_t bee_size_buffer(void *fn, const void *data, size_t size) {
    static const unsigned char empty = 0;
    return ((size_t (*)(const void *, size_t))fn)(size ? data : &empty, size);
}

static int bee_i32_two_bytes(void *fn, const void *left, const void *right, size_t size) {
    // Match the byte-buffer convention even when both spans are empty.
    static const unsigned char empty = 0;
    return ((int (*)(const void *, const void *, size_t))fn)
        (size ? left : &empty, size ? right : &empty, size);
}

static const char *bee_text_cstr0(void *fn) {
    return ((const char *(*)(void))fn)();
}

static int32_t bee_i32_cstr(void *fn, const char *text) {
    return ((int32_t (*)(const char *))fn)(text);
}

static int32_t bee_i32_i32(void *fn, int32_t a) {
    return ((int32_t (*)(int32_t))fn)(a);
}
static int32_t bee_i32_i32_i32(void *fn, int32_t a, int32_t b) {
    return ((int32_t (*)(int32_t, int32_t))fn)(a,b);
}
static int64_t bee_i64_0(void *fn) {
    return ((int64_t (*)(void))fn)();
}
static int64_t bee_i64_i64(void *fn, int64_t a) {
    return ((int64_t (*)(int64_t))fn)(a);
}
static int64_t bee_i64_i64_i64(void *fn, int64_t a, int64_t b) {
    return ((int64_t (*)(int64_t, int64_t))fn)(a, b);
}
// Preserve the full sequence of foreign calls, even for stateful
// providers. The entire range fits a signed 128-bit accumulator: at most
// INT64_MAX calls, each with magnitude no greater than UINT64_MAX.
enum bee_repeat_kind {
    BEE_I32_1, BEE_I32_2, BEE_I64_0, BEE_I64_1, BEE_I64_2, BEE_U64_0, BEE_U64_TEXT
};
typedef struct { uint64_t hi, lo; int negative; } bee_wide_int;
static bee_wide_int bee_sum_calls(void *fn, enum bee_repeat_kind kind,
        int64_t a, int64_t b, unsigned long seed, const unsigned char *text, size_t size,
        unsigned int count, bee_wide_int previous) {
    __int128 total = ((__int128)previous.hi << 64) | previous.lo;
    if (previous.negative) total = -total;
    for (unsigned int i = 0; i < count; ++i) {
        switch (kind) {
        case BEE_I32_1: total += bee_i32_i32(fn, a); break;
        case BEE_I32_2: total += bee_i32_i32_i32(fn, a, b); break;
        case BEE_I64_0: total += bee_i64_0(fn); break;
        case BEE_I64_1: total += bee_i64_i64(fn, a); break;
        case BEE_I64_2: total += bee_i64_i64_i64(fn, a, b); break;
        case BEE_U64_0: total += bee_z_u64(fn); break;
        case BEE_U64_TEXT: total += bee_u64_buffer(fn, seed, text, size); break;
        }
    }
    unsigned __int128 mag = total < 0 ? -total : total;
    return (bee_wide_int){(uint64_t)(mag >> 64), (uint64_t)mag, total < 0};
}

static double bee_f64_f64(void *fn, double a) {
    return ((double (*)(double))fn)(a);
}
static double bee_f64_f64_f64(void *fn, double a, double b) {
    return ((double (*)(double, double))fn)(a,b);
}
static double bee_f64_f64_i32(void *fn, double a, int32_t b) {
    return ((double (*)(double, int32_t))fn)(a,b);
}
static double bee_f64_i32_f64(void *fn, int32_t a, double b) {
    return ((double (*)(int32_t, double))fn)(a,b);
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
	"runtime"
	"strings"
	"sync"
	"syscall"
	"unicode/utf8"
	"unsafe"
)

var nativeHandles = struct {
	sync.Mutex
	handles map[string]unsafe.Pointer
	symbols map[[2]string]unsafe.Pointer
}{handles: map[string]unsafe.Pointer{}, symbols: map[[2]string]unsafe.Pointer{}}

func openPinnedNative(hash, dir string) *os.File {
	if nativeExampleFDs != nil {
		fd, ok := nativeExampleFDs[hash]
		if !ok {
			fail("E_LIBRARY_EXAMPLE: missing captured native library %s", hash)
		}
		owned, err := syscall.Dup(fd)
		if err != nil {
			fail("E_LIBRARY_EXAMPLE: %v", err)
		}
		syscall.CloseOnExec(owned)
		return os.NewFile(uintptr(owned), hash)
	}
	file, err := os.Open(filepath.Join(dir, hash+".so"))
	if err != nil {
		fail("E_NATIVE_ABI: bundled library %s is missing", hash)
	}
	digest := sha256.New()
	n, err := io.Copy(digest, io.LimitReader(file, maxNativeInput+1))
	if err != nil || n > maxNativeInput || fmt.Sprintf("%x", digest.Sum(nil)) != hash {
		file.Close()
		fail("E_NATIVE_ABI: bundled library digest mismatch")
	}
	return file
}

// Set once by the verified in-process Hive launcher; ordinary archives use a sibling directory.
var nativeLibraryDir string

func loadNativeGraph(call nativeCallSpec) unsafe.Pointer {
	dir := nativeLibraryDir
	if dir == "" {
		exe, err := os.Executable()
		if err != nil {
			fail("E_NATIVE_ABI: %v", err)
		}
		dir = filepath.Join(filepath.Dir(exe), "native-libraries")
	}
	hashes := append(append([]string{}, call.deps...), call.hash)
	files := []*os.File{}
	defer func() {
		for _, f := range files {
			f.Close()
		}
	}()
	for _, hash := range hashes {
		files = append(files, openPinnedNative(hash, dir))
	}
	var handle unsafe.Pointer
	ns := C.Lmid_t(C.LM_ID_NEWLM)
	for _, f := range files {
		path := C.CString(fmt.Sprintf("/proc/self/fd/%d", f.Fd()))
		if len(call.deps) == 0 {
			handle = C.dlopen(path, C.RTLD_NOW|C.RTLD_LOCAL)
		} else {
			handle = C.bee_namespace_load(path, &ns)
		}
		C.free(unsafe.Pointer(path))
		if handle == nil {
			fail("E_NATIVE_ABI: bundled library failed to load on this system ABI")
		}
	}
	// The loader may keep an FD-based path; never reuse that FD number.
	retainedNativeFiles = append(retainedNativeFiles, files...)
	files = nil
	return handle
}

func loadNativeSymbol(call nativeCallSpec) unsafe.Pointer {
	nativeHandles.Lock()
	defer nativeHandles.Unlock()
	module := call.hash + ":" + strings.Join(call.deps, ",")
	key := [2]string{module, call.symbol}
	if fn := nativeHandles.symbols[key]; fn != nil {
		return fn
	}
	handle := nativeHandles.handles[module]
	if handle == nil {
		handle = loadNativeGraph(call)
		nativeHandles.handles[module] = handle
	}
	name := C.CString(call.symbol)
	defer C.free(unsafe.Pointer(name))
	fn := C.dlsym(handle, name)
	if fn == nil {
		fail("E_NATIVE_ABI: bundled library has no symbol %s", call.symbol)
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

func nativeU64(value any) C.ulong {
	v, ok := value.(*big.Int)
	if !ok || !v.IsUint64() {
		fail("E_NATIVE_ABI: argument does not fit u64")
	}
	return C.ulong(v.Uint64())
}

func nativeI64(value any) C.int64_t {
	v, ok := value.(*big.Int)
	if !ok || !v.IsInt64() {
		fail("E_NATIVE_ABI: argument does not fit i64")
	}
	return C.int64_t(v.Int64())
}

// A machine runs one immutable program. Cache call metadata per site; do
// not resolve a library until the argument guards have succeeded.
type nativePlanCache struct {
	sites map[*expr]*nativeBoundCall
}

type nativeBoundCall struct {
	spec nativeCallSpec
	fn   unsafe.Pointer
}

// Native loader handles are pinned for the lifetime of the process.
func (site *nativeBoundCall) address() unsafe.Pointer {
	if site.fn == nil {
		site.fn = loadNativeSymbol(site.spec)
	}
	return site.fn
}

func nativeOctets(value any) []byte {
	const message = "E_NATIVE_ABI: expected List[Int] of at most 128 MiB for a read-only byte buffer"
	if raw, ok := value.(inlineNativeOctets); ok {
		if len(raw) > maxNativeInput {
			fail(message)
		}
		return []byte(raw)
	}
	values, ok := listItems(value)
	if !ok || len(values) > maxNativeInput {
		fail(message)
	}
	data := make([]byte, len(values))
	for i, value := range values {
		octet, fits := nativeByteValue(value)
		if !fits {
			fail("E_NATIVE_ABI: byte at index %d must be an Int from 0 to 255", i)
		}
		data[i] = octet
	}
	return data
}

func (cache *nativePlanCache) site(e *expr) *nativeBoundCall {
	site := cache.sites[e]
	if site == nil {
		site = &nativeBoundCall{spec: nativeCall(e)}
		if cache.sites == nil {
			cache.sites = make(map[*expr]*nativeBoundCall)
		}
		cache.sites[e] = site
	}
	return site
}

// Only the lookup and checks of invariant scalar arguments may move out
// of the loop. Never hoist an input, call, guard or binder-dependent value.
func (m *machine) repeatedIntegerSum(value *expr, s *scope, binder string, count int) any {
	if !m.preview || m.work != nil || count < 2 || value.Op != "call" || value.Type != "Int" ||
		len(value.Operands) < 1 || len(value.Operands) > 3 || value.Operands[0].Op != "name" {
		return nil
	}
	for _, e := range value.Operands {
		if e.Op == "name" {
			if name, ok := e.Value.(string); !ok || name == binder {
				return nil
			}
		} else if e.Op != "literal" {
			return nil
		}
	}
	f, _ := s.raw(value.Operands[0].Value.(string)).(*stmt)
	owner, body := m.integerLeaf(f, len(value.Operands)-1)
	if owner == nil {
		return nil
	}
	var args [2]any
	for i, arg := range value.Operands[1:] {
		args[i] = m.eval(arg, s)
	}
	for i, p := range f.Parameters {
		m.guard(args[i], p.Type)
	}

	site := owner.native.site(body)
	var kind C.enum_bee_repeat_kind
	var a, b C.int64_t
	var seed C.ulong
	var text string
	switch site.spec.kind {
	case "i32":
		a = C.int64_t(nativeI32(args[0]))
		kind = C.BEE_I32_1
		if len(f.Parameters) == 2 {
			b = C.int64_t(nativeI32(args[1]))
			kind = C.BEE_I32_2
		}
	case "i64":
		kind = C.BEE_I64_0
		if len(f.Parameters) > 0 {
			a = nativeI64(args[0])
			kind = C.BEE_I64_1
		}
		if len(f.Parameters) == 2 {
			b = nativeI64(args[1])
			kind = C.BEE_I64_2
		}
	case "u64":
		kind = C.BEE_U64_0
	case "u64_text":
		kind = C.BEE_U64_TEXT
		seed = nativeU64(args[0])
		text = args[1].(string)
	default:
		return nil
	}
	fn := site.address()
	// Keep crossings bounded, carrying the exact sum across blocks. Only
	// the final value needs a Bee Int. Both supported targets use 64-bit words.
	var sum C.bee_wide_int
	for count > 0 {
		n := min(count, 256)
		sum = C.bee_sum_calls(fn, kind, a, b, seed, (*C.uchar)(unsafe.Pointer(unsafe.StringData(text))),
			C.size_t(len(text)), C.uint(n), sum)
		count -= n
	}
	runtime.KeepAlive(text)
	total := new(big.Int).SetBits([]big.Word{big.Word(sum.lo), big.Word(sum.hi)})
	if sum.negative != 0 {
		total.Neg(total)
	}
	return total
}

func (cache *nativePlanCache) invoke(e *expr, args []any) any {
	site := cache.site(e)
	call := &site.spec
	if call.kind == "i64" {
		switch len(args) {
		case 0:
			return big.NewInt(int64(C.bee_i64_0(site.address())))
		case 1:
			a := nativeI64(args[0])
			return big.NewInt(int64(C.bee_i64_i64(site.address(), a)))
		default:
			a, b := nativeI64(args[0]), nativeI64(args[1])
			return big.NewInt(int64(C.bee_i64_i64_i64(site.address(), a, b)))
		}
	}
	switch call.kind {
	case "text_cstr0":
		// The provider must return an immutable, readable C string owned
		// by the loaded library. Copy it; never free or keep the pointer.
		const maxText = 4096
		ptr := C.bee_text_cstr0(site.address())
		if ptr == nil {
			fail("E_NATIVE_ABI: text_cstr0 returned NULL")
		}
		length := C.strnlen(ptr, maxText+1)
		if length > maxText {
			fail("E_NATIVE_ABI: text_cstr0 result exceeds 4096 bytes")
		}
		text := C.GoStringN(ptr, C.int(length))
		if !utf8.ValidString(text) {
			fail("E_NATIVE_ABI: text_cstr0 returned invalid UTF-8")
		}
		return text
	case "i32_cstr":
		text, ok := args[0].(string)
		if !ok {
			fail("E_NATIVE_ABI: expected Text for a C string")
		}
		if problem := nativeCStringProblem(text); problem != "" {
			fail("E_NATIVE_ABI: %s", problem)
		}
		// Copy into a private, NUL-terminated buffer. The read-only ABI
		// borrows the pointer just for this synchronous call.
		data := make([]byte, len(text)+1)
		copy(data, text)
		result := C.bee_i32_cstr(site.address(), (*C.char)(unsafe.Pointer(unsafe.SliceData(data))))
		runtime.KeepAlive(data)
		return big.NewInt(int64(result))
	case "u64_text":
		seed := nativeU64(args[0])
		value, ok := args[1].(string)
		if !ok {
			fail("E_NATIVE_ABI: expected Text for a read-only buffer")
		}
		result := C.bee_u64_buffer(site.address(), seed,
			(*C.uchar)(unsafe.Pointer(unsafe.StringData(value))), C.size_t(len(value)))
		runtime.KeepAlive(value)
		return new(big.Int).SetUint64(uint64(result))
	case "u64_bytes":
		seed := nativeU64(args[0])
		data := nativeOctets(args[1])
		// The private buffer contains no Go pointers. Only the duration of
		// this synchronous call is covered by the borrowed buffer contract.
		result := C.bee_u64_buffer(site.address(), seed,
			(*C.uchar)(unsafe.Pointer(unsafe.SliceData(data))), C.size_t(len(data)))
		runtime.KeepAlive(data)
		return new(big.Int).SetUint64(uint64(result))
	case "u64_seed_last_bytes":
		seed := nativeU64(args[0])
		data := nativeOctets(args[1])
		result := C.bee_u64_seed_last_buffer(site.address(), C.uint64_t(seed),
			unsafe.Pointer(unsafe.SliceData(data)), C.size_t(len(data)))
		runtime.KeepAlive(data)
		return new(big.Int).SetUint64(uint64(result))
	case "i32_two_bytes":
		left := nativeOctets(args[0])
		right := nativeOctets(args[1])
		if len(left) != len(right) {
			fail("E_NATIVE_ABI: paired byte buffers must have equal lengths")
		}
		result := C.bee_i32_two_bytes(site.address(),
			unsafe.Pointer(unsafe.SliceData(left)), unsafe.Pointer(unsafe.SliceData(right)), C.size_t(len(left)))
		runtime.KeepAlive(left)
		runtime.KeepAlive(right)
		return big.NewInt(int64(result))
	case "size_bytes":
		data := nativeOctets(args[0])
		result := C.bee_size_buffer(site.address(), unsafe.Pointer(unsafe.SliceData(data)), C.size_t(len(data)))
		runtime.KeepAlive(data)
		return new(big.Int).SetUint64(uint64(result))
	}
	var a, b C.int32_t
	var x, y C.double
	switch call.kind {
	case "f64_f64_i32":
		x, b = C.double(num(args[0])), nativeI32(args[1])
		return float64(C.bee_f64_f64_i32(site.address(), x, b))
	case "f64_i32_f64":
		a, y = nativeI32(args[0]), C.double(num(args[1]))
		return float64(C.bee_f64_i32_f64(site.address(), a, y))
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
	fn := site.address()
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
