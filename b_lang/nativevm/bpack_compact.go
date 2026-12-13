// The compact form encodes just a pure, edition-marked BIR program: the
// 2-byte magic "B2", the little-endian CRC-32 (IEEE) of the compressed
// payload, one raw DEFLATE stream. Six header bytes keep the format overhead
// within 5% from a 120-byte payload. BPB1 (4-byte magic plus SHA-256) stays
// readable. Neither checksum is a
// signature; both detect damage. ZIP v1 covers multiple files, hosted
// targets, explicit requirements and unmarked BIR.
package main

import (
	"bufio"
	"bytes"
	"compress/flate"
	"crypto/sha256"
	"encoding/binary"
	"errors"
	"fmt"
	"hash"
	"hash/crc32"
	"io"
	"os"
	"strings"
)

const compactMagic = "B2"
const legacyCompactMagic = "BPB1"
const compactHeaderSize = len(compactMagic) + crc32.Size
const maxCompactBIR = 128 << 20

func encodeCompact(raw []byte) ([]byte, error) {
	var out bytes.Buffer
	out.WriteString(compactMagic)
	var digest [crc32.Size]byte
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
	binary.LittleEndian.PutUint32(out.Bytes()[len(compactMagic):compactHeaderSize], crc32.ChecksumIEEE(out.Bytes()[compactHeaderSize:]))
	return out.Bytes(), nil
}

// A nil payload without an error means a different representation (e.g. ZIP).
func readCompactBIRFile(f *os.File) ([]byte, error) {
	info, err := f.Stat()
	if err != nil {
		return nil, err
	}
	return decodeCompact(io.NewSectionReader(f, 0, info.Size()), info.Size())
}

func decodeCompact(r io.Reader, size int64) ([]byte, error) {
	reader := bufio.NewReader(r)
	head, err := reader.Peek(len(legacyCompactMagic))
	if err != nil && len(head) < len(compactMagic) {
		return nil, nil
	}
	var check hash.Hash
	switch {
	case string(head[:len(compactMagic)]) == compactMagic:
		check = crc32.NewIEEE()
		reader.Discard(len(compactMagic))
	case string(head) == legacyCompactMagic:
		check = sha256.New()
		reader.Discard(len(legacyCompactMagic))
	default:
		return nil, nil
	}
	if size > int64(2*maxCompactBIR+len(legacyCompactMagic)+sha256.Size) {
		return nil, errors.New("oversized compact bpack")
	}
	digest := make([]byte, check.Size())
	if _, err = io.ReadFull(reader, digest); err != nil {
		return nil, err
	}
	if check.Size() == crc32.Size {
		// hash/crc32 Sum appends big-endian; the format stores little-endian.
		digest[0], digest[1], digest[2], digest[3] = digest[3], digest[2], digest[1], digest[0]
	}
	stream := bufio.NewReader(io.TeeReader(reader, check))
	inflater := flate.NewReader(stream)
	defer inflater.Close()
	raw, err := io.ReadAll(io.LimitReader(inflater, maxCompactBIR+1))
	if err != nil {
		return nil, err
	}
	if len(raw) > maxCompactBIR {
		return nil, errors.New("oversized BIR in compact bpack")
	}
	if _, err = stream.ReadByte(); err != io.EOF {
		return nil, errors.New("unexpected data after compact bpack")
	}
	if !bytes.Equal(digest, check.Sum(nil)) {
		return nil, errors.New("compact BIR checksum mismatch")
	}
	return raw, nil
}

func checkedCompact(filename string) (*program, []byte, error) {
	f, err := os.Open(filename)
	if err != nil {
		return nil, nil, err
	}
	defer f.Close()
	return checkedCompactFile(f)
}

func checkedCompactFile(f *os.File) (*program, []byte, error) {
	raw, err := readCompactBIRFile(f)
	if err != nil || raw == nil {
		return nil, nil, err
	}
	p := loadProgram(raw)
	if strings.TrimSpace(p.Edition) == "" {
		return nil, nil, errors.New("compact BIR requires an explicit language edition")
	}
	return p, raw, nil
}

// A nil program means the file uses a different representation (e.g. ZIP).
func readCompact(filename string) (*program, *bundleManifest, error) {
	p, raw, err := checkedCompact(filename)
	if err != nil || p == nil {
		return nil, nil, err
	}
	return p, compactManifest(raw, p), nil
}

func compactManifest(raw []byte, p *program) *bundleManifest {
	m := pureManifest(int64(len(raw)), fmt.Sprintf("%x", sha256.Sum256(raw)), p.Edition)
	return &m
}
