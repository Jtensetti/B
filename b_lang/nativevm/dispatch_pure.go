//go:build bee_pure_runner

package main

import (
	"fmt"
	"os"
)

func dispatch(_ *os.File, _ string) int {
	fmt.Fprintln(os.Stderr, "E_BIR: this Bee runner needs an embedded pure program")
	return 2
}
