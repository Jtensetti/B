package main

import (
	"io"
	"os"

	"b-lang/bvm/internal/zstd"
)

// A ZIP reader opens each library and data file separately. Reuse decoder
// windows and tables across finished reads while keeping active readers private.
// Only this archive retains idle decoders. Releasing it releases their memory.
type zstdDecoders chan *zstd.Reader

type zstdMember struct {
	decoder *zstd.Reader
	pool    zstdDecoders
}

func (pool zstdDecoders) open(input io.Reader) io.ReadCloser {
	var decoder *zstd.Reader
	select {
	case decoder = <-pool:
		decoder.Reset(input)
	default:
		decoder = zstd.NewReader(input)
	}
	return &zstdMember{decoder: decoder, pool: pool}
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
		select {
		case member.pool <- member.decoder:
		default:
		}
		member.decoder = nil
		member.pool = nil
	}
	return nil
}
