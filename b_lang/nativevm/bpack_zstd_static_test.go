//go:build bpack_static_zstd && cgo

package main

import (
	"archive/zip"
	"bytes"
	"crypto/sha256"
	"debug/elf"
	"debug/macho"
	"debug/pe"
	"encoding/binary"
	"encoding/json"
	"fmt"
	"hash/crc32"
	"os"
	"path/filepath"
	"runtime"
	"strings"
	"testing"
)

func TestStaticZstdHasNoRuntimeDecoderLibrary(t *testing.T) {
	binary, err := os.Executable()
	if err != nil {
		t.Fatal(err)
	}
	var imports []string
	switch runtime.GOOS {
	case "linux":
		image, err := elf.Open(binary)
		if err != nil {
			t.Fatal(err)
		}
		defer image.Close()
		imports, err = image.ImportedLibraries()
		if err != nil {
			t.Fatal(err)
		}
	case "darwin":
		image, err := macho.Open(binary)
		if err != nil {
			t.Fatal(err)
		}
		defer image.Close()
		imports, err = image.ImportedLibraries()
		if err != nil {
			t.Fatal(err)
		}
	case "windows":
		image, err := pe.Open(binary)
		if err != nil {
			t.Fatal(err)
		}
		defer image.Close()
		// ImportedSymbols includes the defining DLL in each symbol name.
		imports, err = image.ImportedSymbols()
		if err != nil {
			t.Fatal(err)
		}
	default:
		t.Skip("dynamic import audit covers the six native delivery targets")
	}
	for _, name := range imports {
		library := strings.ToLower(name)
		if strings.Contains(library, "zstd") || strings.Contains(library, "libdeflate") {
			t.Fatalf("executable imports the decoder dynamically: %s", name)
		}
	}
}

func TestStaticZstdPreservesFullBlocksAndPortableFallback(t *testing.T) {
	const block = 128 << 10
	// Each independent frame contains one RLE block. A 16 MiB declared
	// window exercises an older valid encoding supported by the portable
	// reader even when it contains no long-distance references.
	frame := func(value byte, largeWindow bool) []byte {
		raw := []byte{0x28, 0xb5, 0x2f, 0xfd}
		if largeWindow {
			raw = append(raw, 0, 0x70)
		} else {
			raw = binary.LittleEndian.AppendUint32(append(raw, 0xa0), block)
		}
		header := block<<3 | 3 // RLE and last-block marker.
		return append(raw, byte(header&255), byte((header>>8)&255), byte(header>>16), value)
	}
	want := append(bytes.Repeat([]byte{'a'}, block), bytes.Repeat([]byte{'b'}, block)...)
	spec := bundleFile{Path: "data", Size: int64(len(want)), SHA256: fmt.Sprintf("%x", sha256.Sum256(want))}
	for _, test := range []struct {
		name                string
		largeWindow, badCRC bool
	}{
		{"consecutive full output blocks", false, false},
		{"reset after partial output", true, false},
		{"reject incorrect ZIP checksum", false, true},
	} {
		t.Run(test.name, func(t *testing.T) {
			encoded := append(frame('a', false), frame('b', test.largeWindow)...)
			archive := filepath.Join(t.TempDir(), "sample.bpack")
			file, err := os.Create(archive)
			if err != nil {
				t.Fatal(err)
			}
			writer := zip.NewWriter(file)
			h := zip.FileHeader{Name: "blobs/" + spec.SHA256, Method: zipZstd, CRC32: crc32.ChecksumIEEE(want),
				UncompressedSize64: uint64(len(want)), CompressedSize64: uint64(len(encoded))}
			if test.badCRC {
				h.CRC32++
			}
			body, err := writer.CreateRaw(&h)
			if err != nil {
				t.Fatal(err)
			}
			if _, err := body.Write(encoded); err != nil {
				t.Fatal(err)
			}
			header, err := writer.Create("bpack.json")
			if err != nil {
				t.Fatal(err)
			}
			if err := json.NewEncoder(header).Encode(bundleManifest{Format: "bpack", Version: 1, Edition: "0.37"}); err != nil {
				t.Fatal(err)
			}
			if err := writer.Close(); err != nil {
				t.Fatal(err)
			}
			if err := file.Close(); err != nil {
				t.Fatal(err)
			}
			b, err := openBundle(archive)
			if err != nil {
				t.Fatal(err)
			}
			defer b.release()
			output, err := os.CreateTemp(t.TempDir(), "native-*")
			if err != nil {
				t.Fatal(err)
			}
			defer output.Close()
			err = b.writeNativeZstd(output, spec, b.members[h.Name])
			if (err != nil) != (test.largeWindow || test.badCRC) {
				t.Fatalf("unexpected native result: %v", err)
			}
			if test.largeWindow {
				st, err := output.Stat()
				if err != nil || st.Size() != block {
					t.Fatalf("native path did not stop after the first frame: %v, %v", st, err)
				}
			}
			result := filepath.Join(t.TempDir(), "file")
			err = b.writeNewFile(result, spec)
			if (err != nil) != test.badCRC {
				t.Fatalf("unexpected final result: %v", err)
			}
			if !test.badCRC {
				raw, err := os.ReadFile(result)
				if err != nil || !bytes.Equal(raw, want) {
					t.Fatalf("final bytes did not match: %v", err)
				}
			}
		})
	}
}
