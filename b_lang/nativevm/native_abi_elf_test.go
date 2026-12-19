//go:build bee_native_cabi && linux && (amd64 || arm64) && cgo

package main

import (
	"bytes"
	"debug/elf"
	"testing"
)

func TestCallableELFSymbol(t *testing.T) {
	for _, binding := range []elf.SymBind{elf.STB_GLOBAL, elf.STB_WEAK} {
		for _, kind := range []elf.SymType{elf.STT_FUNC, 10, elf.STT_TLS, elf.STT_OBJECT, elf.STT_NOTYPE, elf.STT_FILE} {
			want := kind == elf.STT_FUNC || kind == 10
			if callableELFSymbol(elf.ST_INFO(binding, kind)) != want {
				t.Fatal(binding, kind)
			}
		}
	}
}

func TestStoredListNativeOctetsMatchOrdinaryLists(t *testing.T) {
	ordinary := []any{integer(0), integer(127), integer(255)}
	stored := storedTestList(ordinary...)
	if got, want := nativeOctets(stored), nativeOctets(ordinary); !bytes.Equal(got, want) {
		t.Fatalf("stored native octets %v, want %v", got, want)
	}
	for _, values := range [][]any{{integer(256)}, {false}} {
		_, want := jsonObservation(func() any { return nativeOctets(values) })
		_, got := jsonObservation(func() any { return nativeOctets(storedTestList(values...)) })
		if got == "" || got != want {
			t.Fatalf("stored native diagnostic %q, want %q", got, want)
		}
	}
}
