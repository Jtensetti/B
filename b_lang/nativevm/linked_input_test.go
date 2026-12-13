//go:build bee_toolchain_v2 && !bee_pure_runner

package main

import (
	"bytes"
	"crypto/sha256"
	"encoding/binary"
	"fmt"
	"os"
	"strings"
	"testing"
)

func TestCompilerInput(t *testing.T) {
	orig, pin := releaseCompiler, releaseCompilerSHA256
	defer func() { releaseCompiler, releaseCompilerSHA256 = orig, pin }()
	image := func(body []byte, damage bool) *os.File {
		t.Helper()
		f, err := os.CreateTemp(t.TempDir(), "tool-*")
		if err != nil {
			t.Fatal(err)
		}
		t.Cleanup(func() { f.Close() })
		if _, err = f.WriteString("runner"); err != nil {
			t.Fatal(err)
		}
		if body != nil {
			var footer [footerSize]byte
			digest := sha256.Sum256(body)
			if damage {
				digest[0] ^= 1
			}
			binary.LittleEndian.PutUint64(footer[:8], uint64(len(body)))
			copy(footer[8:], digest[:])
			copy(footer[8+sha256.Size:], toolMagic)
			if _, err = f.Write(body); err != nil {
				t.Fatal(err)
			}
			if _, err = f.Write(footer[:]); err != nil {
				t.Fatal(err)
			}
		}
		return f
	}
	reject := func(exe *os.File, want string) {
		t.Helper()
		defer func() {
			got, ok := recover().(fault)
			if !ok || !strings.Contains(got.msg, want) {
				t.Fatalf("expected early fault containing %q, got %#v", want, got)
			}
		}()
		compilerInput(exe)
	}
	bytesOf := func(raw string) []byte {
		t.Helper()
		b, err := encodeCompact([]byte(raw))
		if err != nil {
			t.Fatal(err)
		}
		return b
	}
	check := func(exe *os.File, want string, trim int64) {
		t.Helper()
		get, n := compilerInput(exe)
		if n != trim || !bytes.Equal(get(), []byte(want)) {
			t.Fatalf("wrong compiler or trim, got trim %d, want %d", n, trim)
		}
	}
	plain := image(nil, false)
	releaseCompiler, releaseCompilerSHA256 = nil, ""
	reject(plain, "install a compiler")
	releaseCompiler = []byte("unexpected format")
	reject(plain, "invalid linked compiler")
	releaseCompiler = bytesOf("linked")
	check(plain, "linked", 0)
	damaged := bytes.Clone(releaseCompiler)
	damaged[compactHeaderSize-1] ^= 1
	releaseCompiler = damaged
	reject(plain, "invalid linked compiler")
	releaseCompiler = bytesOf("linked")
	releaseCompilerSHA256 = fmt.Sprintf("%x", sha256.Sum256(releaseCompiler))
	check(plain, "linked", 0)
	releaseCompiler = damaged
	reject(plain, "linked compiler checksum mismatch")
	releaseCompiler = bytesOf("replacement")
	reject(plain, "linked compiler checksum mismatch")
	releaseCompiler = bytesOf("linked")
	appended := bytesOf("appended")
	check(image(appended, false), "appended", int64(len(appended)+footerSize))
	check(image([]byte("legacy"), false), "legacy", int64(6+footerSize))
	reject(image(appended, true), "checksum mismatch")
	reject(image(damaged, false), "checksum mismatch")
	reject(image([]byte("B2"), false), "E_TOOLCHAIN")
}
