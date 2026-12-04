//go:build bee_native_cabi && linux && (amd64 || arm64) && cgo

package main

/*
#define _GNU_SOURCE
#include <fcntl.h>
#include <sys/mman.h>
static int bee_example_memfd(void) {
	return memfd_create("bee-example", MFD_ALLOW_SEALING | MFD_CLOEXEC);
}
static int bee_example_seal(int fd) {
	return fcntl(fd, F_ADD_SEALS, F_SEAL_WRITE | F_SEAL_GROW | F_SEAL_SHRINK | F_SEAL_SEAL);
}
static int bee_example_sealed(int fd) {
	int required = F_SEAL_WRITE | F_SEAL_GROW | F_SEAL_SHRINK | F_SEAL_SEAL;
	int seals = fcntl(fd, F_GET_SEALS);
	return seals >= 0 && (seals & required) == required;
}
*/
import "C"

import (
	"bytes"
	"crypto/sha256"
	"fmt"
	"io"
	"os"
	"strings"
	"syscall"
)

const nativeExampleCommand = "__bee_native_example"
const maxNativeExampleFDs = 64
const maxNativeExampleComb = 16 << 20

// Used only inside the private replay entry point, never by a delivered app.
var nativeExampleFDs map[string]int

func exampleSealedFiles(files map[string][]byte) ([]string, []*os.File) {
	var hashes []string
	var descriptors []*os.File
	ok := false
	defer func() {
		if !ok {
			for _, f := range descriptors {
				f.Close()
			}
		}
	}()
	total := 0
	for _, name := range sortedModuleNames(files) {
		suffix, found := strings.CutPrefix(name, "native-libraries/")
		if !found {
			continue
		}
		hash, so := strings.CutSuffix(suffix, ".so")
		data := files[name]
		total += len(data)
		if !so || !validHash(hash) || total > maxNativeInput || len(hashes) == maxNativeExampleFDs {
			return nil, nil
		}
		// Verify the exact captured blob once, then seal its copy before any
		// child can receive it. Delivered Hive readers use their own checks.
		if fmt.Sprintf("%x", sha256.Sum256(data)) != hash {
			fail("E_LIBRARY_EXAMPLE: captured library digest mismatch")
		}
		fd := C.bee_example_memfd()
		if fd < 0 {
			return nil, nil
		}
		f := os.NewFile(uintptr(fd), name)
		descriptors = append(descriptors, f)
		if _, err := f.Write(data); err != nil || C.bee_example_seal(fd) != 0 {
			return nil, nil
		}
		// Some systems permit memfd but disallow executable mappings. Detect
		// that before any case executes and use verified on-disk files there.
		probe, err := syscall.Mmap(int(fd), 0, 1, syscall.PROT_READ|syscall.PROT_EXEC, syscall.MAP_PRIVATE)
		if err != nil {
			return nil, nil
		}
		syscall.Munmap(probe)
		hashes = append(hashes, hash)
	}
	ok = len(hashes) != 0
	return hashes, descriptors
}

func runNativeExample(hashes []string) int {
	if len(hashes) == 0 || len(hashes) > maxNativeExampleFDs {
		fail("E_LIBRARY_EXAMPLE: invalid replay descriptors")
	}
	nativeExampleFDs = map[string]int{}
	for i, hash := range hashes {
		fd := i + 3 // exec.Cmd.ExtraFiles starts at descriptor 3.
		if !validHash(hash) || nativeExampleFDs[hash] != 0 || C.bee_example_sealed(C.int(fd)) == 0 {
			fail("E_LIBRARY_EXAMPLE: expected a unique sealed replay descriptor")
		}
		nativeExampleFDs[hash] = fd
	}
	raw, err := io.ReadAll(io.LimitReader(os.Stdin, maxNativeExampleComb+1))
	if err != nil || len(raw) > maxNativeExampleComb {
		fail("E_LIBRARY_EXAMPLE: could not read replay Comb")
	}
	execute(loadProgram(raw), bytes.NewReader(nil), os.Stdout)
	return 0
}
