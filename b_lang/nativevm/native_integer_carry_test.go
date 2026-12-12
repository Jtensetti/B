//go:build bee_native_cabi && linux && (amd64 || arm64) && cgo

package main

import (
	"crypto/sha256"
	"fmt"
	"math"
	"math/big"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
)

func TestRepeatedIntegerBlockCarry(t *testing.T) {
	if _, err := exec.LookPath("cc"); err != nil {
		t.Skip("the stateful provider fixture requires cc")
	}
	dir := t.TempDir()
	old := nativeLibraryDir
	nativeLibraryDir = dir
	defer func() { nativeLibraryDir = old }()
	temp := filepath.Join(dir, "lib.so")
	cc := exec.Command("cc", "-O2", "-fPIC", "-shared", "-x", "c", "-", "-o", temp)
	cc.Stdin = strings.NewReader(`
#include <stddef.h>
#include <stdint.h>
unsigned long tally(unsigned long seed, const unsigned char *p, size_t n) {
    static unsigned long calls;
    return UINT64_MAX - ((calls++) % 257) - seed - n - p[0];
}
int64_t swing(void) {
    static unsigned long calls;
    return calls++ % 513 < 256 ? INT64_MIN : INT64_MAX;
}
`)
	if data, err := cc.CombinedOutput(); err != nil {
		t.Fatalf("%v %s", err, data)
	}
	so, err := os.ReadFile(temp)
	if err != nil {
		t.Fatal(err)
	}
	hash := fmt.Sprintf("%x", sha256.Sum256(so))
	if err := os.Rename(temp, filepath.Join(dir, hash+".so")); err != nil {
		t.Fatal(err)
	}
	m, l, leaf := integerFixture()
	leaf.Expression.Value = hash + ":tally:u64_text"
	s := (&scope{}).child()
	s.values["link"] = l
	s.values["data"] = "xy"
	call := &expr{Op: "call", Type: "Int", Operands: []*expr{
		{Op: "name", Value: "link"}, {Op: "literal", Value: big.NewInt(5)}, {Op: "name", Value: "data"},
	}}
	// One full period spans a block boundary. Each index 0..256
	// occurs exactly once, with mean 128.
	want := new(big.Int).SetUint64(math.MaxUint64 - 128 - 5 - 2 - 'x')
	want.Mul(want, big.NewInt(257))
	allocs := testing.AllocsPerRun(100, func() {
		got, ok := m.repeatedIntegerSum(call, s, "i", 257).(*big.Int)
		if !ok || got.Cmp(want) != 0 {
			t.Fatalf("unsigned sum = %v, want %v", got, want)
		}
	})
	t.Logf("allocations for 257 stateful buffer calls: %.0f", allocs)

	// The first block is deeply negative. The second leaves -256,
	// then the final call crosses zero.
	s.values["swing"] = &stmt{Op: "fn", Name: "swing", Type: "Int",
		Expression: &expr{Op: "native_cabi_v1", Type: "Int", Value: hash + ":swing:i64"}}
	call = &expr{Op: "call", Type: "Int", Operands: []*expr{{Op: "name", Value: "swing"}}}
	got, ok := m.repeatedIntegerSum(call, s, "i", 513).(*big.Int)
	if !ok || got.Cmp(big.NewInt(math.MaxInt64-256)) != 0 {
		t.Fatalf("signed sum = %v, want %d", got, math.MaxInt64-256)
	}
}
