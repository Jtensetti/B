// BPB1 encodes just a pure, edition-marked BIR program. ZIP v1 covers
// multiple files, hosted targets, explicit requirements and unmarked BIR.
package main

import (
	"bufio"
	"bytes"
	"compress/flate"
	"crypto/sha256"
	"errors"
	"fmt"
	"io"
	"os"
	"strings"
)

const compactMagic = "BPB1"
const compactHeaderSize = len(compactMagic) + sha256.Size
const maxCompactBIR = 128 << 20

func encodeCompact(raw []byte) ([]byte, error) {
	var out bytes.Buffer
	out.WriteString(compactMagic)
	var digest [sha256.Size]byte
	out.Write(digest[:])
	compressor, err := flate.NewWriter(&out, flate.DefaultCompression)
	if err != nil {
		return nil, err
	}
	if _, err = compressor.Write(raw); err != nil {
		return nil, err
	}
	if err = compressor.Close(); err != nil {
		return nil, err
	}
	digest = sha256.Sum256(out.Bytes()[compactHeaderSize:])
	copy(out.Bytes()[len(compactMagic):compactHeaderSize], digest[:])
	return out.Bytes(), nil
}

// A nil program means the file uses a different representation (e.g. ZIP).
func readCompact(filename string) (*program, *bundleManifest, error) {
	f, err := os.Open(filename)
	if err != nil {
		return nil, nil, err
	}
	defer f.Close()
	reader := bufio.NewReader(f)
	var magic [len(compactMagic)]byte
	if _, err = io.ReadFull(reader, magic[:]); err != nil || string(magic[:]) != compactMagic {
		return nil, nil, nil
	}
	info, err := f.Stat()
	if err != nil {
		return nil, nil, err
	}
	if info.Size() > int64(2*maxCompactBIR+compactHeaderSize) {
		return nil, nil, errors.New("oversized compact bpack")
	}
	var digest [sha256.Size]byte
	if _, err = io.ReadFull(reader, digest[:]); err != nil {
		return nil, nil, err
	}
	hash := sha256.New()
	stream := bufio.NewReader(io.TeeReader(reader, hash))
	inflater := flate.NewReader(stream)
	defer inflater.Close()
	raw, err := io.ReadAll(io.LimitReader(inflater, maxCompactBIR+1))
	if err != nil {
		return nil, nil, err
	}
	if len(raw) > maxCompactBIR {
		return nil, nil, errors.New("oversized BIR in compact bpack")
	}
	if _, err = stream.ReadByte(); err != io.EOF {
		return nil, nil, errors.New("unexpected data after compact bpack")
	}
	if !bytes.Equal(digest[:], hash.Sum(nil)) {
		return nil, nil, errors.New("compact BIR checksum mismatch")
	}
	p := loadProgram(raw)
	if strings.TrimSpace(p.Edition) == "" {
		return nil, nil, errors.New("compact BIR requires an explicit language edition")
	}
	m := pureManifest(int64(len(raw)), fmt.Sprintf("%x", sha256.Sum256(raw)), p.Edition)
	return p, &m, nil
}
