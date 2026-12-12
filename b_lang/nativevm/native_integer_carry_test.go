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

func statefulProvider(t *testing.T) string {
	t.Helper()
	if _, err := exec.LookPath("cc"); err != nil {
		t.Skip("the stateful provider fixture requires cc")
	}
	dir := t.TempDir()
	old := nativeLibraryDir
	nativeLibraryDir = dir
	t.Cleanup(func() { nativeLibraryDir = old })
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
	return hash
}

func TestRepeatedIntegerBlockCarry(t *testing.T) {
	hash := statefulProvider(t)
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

// Use a whole period of the stateful provider. A boxed alias remains
// correct even when evaluating the seed triggers materialization.
func TestStoredOctetsAcrossProviderCalls(t *testing.T) {
	hash := statefulProvider(t)
	m, link, leaf := integerFixture()
	link.Parameters[1].Type = "List[Int]"
	leaf.Parameters[1].Type = "List[Int]"
	leaf.Expression.Operands[1].Type = "List[Int]"
	leaf.Expression.Value = hash + ":tally:u64_bytes"
	s := (&scope{}).child()
	s.values["link"] = link
	xs := &storedOctets{raw: []byte{255, 0, 3}}
	s.values["data"] = xs
	data := &expr{Op: "name", Value: "data", Type: "List[Int]"}
	s.values["alias"] = m.binding(data, s)
	call := &expr{Op: "call", Type: "Int", Operands: []*expr{
		{Op: "name", Value: "link"}, {Op: "literal", Value: integer(5)}, {Op: "name", Value: "alias", Type: "List[Int]"},
	}}
	for i := 0; i < 257; i++ {
		seed := uint64(5)
		if i == 256 {
			call.Operands[1] = &expr{Op: "core", Type: "Int", Value: "sum", Operands: []*expr{data}}
			seed = 258
		}
		got := m.eval(call, s).(*big.Int)
		want := uint64(math.MaxUint64) - uint64(i) - seed - 3 - 255
		if !got.IsUint64() || got.Uint64() != want || (i < 256 && xs.boxed != nil) {
			t.Fatalf("iteration %d, got %v, want %d", i, got, want)
		}
	}
	if !equal(s.get("data"), inputOctets([]byte{255, 0, 3})) {
		t.Fatal("input changed")
	}
}
