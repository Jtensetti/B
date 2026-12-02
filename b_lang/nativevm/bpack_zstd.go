package main

import (
	"io"
	"os"
	"sync"

	"b-lang/bvm/internal/zstd"
)

// A ZIP reader opens each library and data file separately. Reuse decoder
// windows and tables across finished reads while keeping active readers private.
var zstdDecoders sync.Pool

type zstdMember struct {
	decoder *zstd.Reader
}

func openZstdMember(input io.Reader) io.ReadCloser {
	decoder, ok := zstdDecoders.Get().(*zstd.Reader)
	if ok {
		decoder.Reset(input)
	} else {
		decoder = zstd.NewReader(input)
	}
	return &zstdMember{decoder: decoder}
}

func (member *zstdMember) Read(p []byte) (int, error) {
	if member.decoder == nil {
		return 0, os.ErrClosed
	}
	return member.decoder.Read(p)
}

func (member *zstdMember) Close() error {
	if member.decoder != nil {
		member.decoder.Reset(nil)
		zstdDecoders.Put(member.decoder)
		member.decoder = nil
	}
	return nil
}
