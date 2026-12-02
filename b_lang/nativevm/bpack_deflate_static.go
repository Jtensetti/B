//go:build bpack_static_deflate && cgo

package main

// #include <libdeflate.h>
import "C"

import (
	"errors"
	"io"
	"unsafe"
)

type staticIndexedInflater struct {
	decoder        *C.struct_libdeflate_decompressor
	source, target []byte
}

func newIndexedInflater(buf []byte) indexedInflater {
	decoder := C.libdeflate_alloc_decompressor()
	if decoder == nil {
		return newGoIndexedInflater(buf)
	}
	return &staticIndexedInflater{decoder: decoder, source: buf, target: make([]byte, restartBlock)}
}

func (d *staticIndexedInflater) close() { C.libdeflate_free_decompressor(d.decoder) }

func (d *staticIndexedInflater) inflate(input io.Reader, compressed int64, output io.Writer, expected int64) error {
	// Writers can legally insert arbitrary empty blocks. Keep this fast path
	// bounded; the ZIP streaming reader can still handle such members.
	const maxInput = restartBlock + 64<<10 + 5
	if compressed <= 0 || compressed > maxInput || expected <= 0 || expected > restartBlock {
		return errors.New("DEFLATE segment outside native decoder limits")
	}
	if int64(cap(d.source)) < compressed {
		d.source = make([]byte, maxInput)
	}
	source := d.source[:compressed]
	if _, err := io.ReadFull(input, source); err != nil {
		return err
	}
	var used, produced C.size_t
	status := C.libdeflate_deflate_decompress_ex(d.decoder, unsafe.Pointer(&source[0]), C.size_t(len(source)),
		unsafe.Pointer(&d.target[0]), C.size_t(expected), &used, &produced)
	if status != C.LIBDEFLATE_SUCCESS || int64(used) != compressed || int64(produced) != expected {
		return errors.New("incomplete or wrong-sized native DEFLATE block")
	}
	n, err := output.Write(d.target[:expected])
	if err == nil && int64(n) != expected {
		return io.ErrShortWrite
	}
	return err
}
