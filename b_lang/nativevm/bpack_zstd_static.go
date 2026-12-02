//go:build bpack_static_zstd && cgo

package main

/*
#include <zstd.h>

// All pointers refer to the current call only. The context owns its own history.
static size_t readZstdBlock(ZSTD_DStream *stream, const void *input, size_t inLength,
                            void *output, size_t outLength, size_t *used, size_t *made) {
    ZSTD_inBuffer source = {input, inLength, 0};
    ZSTD_outBuffer target = {output, outLength, 0};
    size_t result = ZSTD_decompressStream(stream, &target, &source);
    *used = source.pos;
    *made = target.pos;
    return result;
}
*/
import "C"

import (
	"archive/zip"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"fmt"
	"hash/crc32"
	"io"
	"os"
	"unsafe"
)

const nativeZstdAvailable = true

func (b *bundle) writeNativeZstd(file *os.File, spec bundleFile, member *zip.File) error {
	raw, err := member.OpenRaw()
	if err != nil {
		return err
	}
	decoder := C.ZSTD_createDStream()
	if decoder == nil {
		return errors.New("cannot allocate Zstandard context")
	}
	defer C.ZSTD_freeDStream(decoder)
	// B's portable decoder retains at most 8 MiB of back-reference history.
	if status := C.ZSTD_DCtx_setParameter(decoder, C.ZSTD_d_windowLogMax, 23); C.ZSTD_isError(status) != 0 {
		return errors.New(C.GoString(C.ZSTD_getErrorName(status)))
	}
	output := b.takeBuffer()
	defer func() { b.inflaters <- output }()
	storage := make([]byte, 128<<10)
	var pending []byte
	var sourceErr error
	var written int64
	var finished, drain bool
	hash, crc := sha256.New(), crc32.NewIEEE()
	sink := io.MultiWriter(file, hash, crc)
	for {
		if len(pending) == 0 && !drain {
			if sourceErr == nil {
				var n int
				n, sourceErr = raw.Read(storage)
				pending = storage[:n]
			}
			if len(pending) == 0 {
				if sourceErr == nil {
					continue
				}
				if sourceErr != io.EOF {
					return sourceErr
				}
				if !finished {
					return io.ErrUnexpectedEOF
				}
				break
			}
		}
		var input unsafe.Pointer
		if len(pending) > 0 {
			input = unsafe.Pointer(&pending[0])
		}
		var used, made C.size_t
		status := C.readZstdBlock(decoder, input, C.size_t(len(pending)),
			unsafe.Pointer(&output[0]), C.size_t(len(output)), &used, &made)
		if C.ZSTD_isError(status) != 0 {
			return errors.New(C.GoString(C.ZSTD_getErrorName(status)))
		}
		pending = pending[int(used):]
		finished = status == 0
		drain = !finished && int(made) == len(output)
		if int64(made) > spec.Size-written {
			return fmt.Errorf("Zstandard data exceeds the sealed size: %s", spec.Path)
		}
		if made > 0 {
			if _, err := sink.Write(output[:int(made)]); err != nil {
				return err
			}
			written += int64(made)
		}
	}
	if written != spec.Size || crc.Sum32() != member.CRC32 || hex.EncodeToString(hash.Sum(nil)) != spec.SHA256 {
		return fmt.Errorf("checksum mismatch: %s", spec.Path)
	}
	return nil
}
