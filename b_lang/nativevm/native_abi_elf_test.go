//go:build bee_native_cabi && linux && (amd64 || arm64) && cgo

package main

import (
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
