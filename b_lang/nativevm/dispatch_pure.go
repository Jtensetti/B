//go:build bee_pure_runner && !bee_go_host

package main

import (
	"fmt"
	"os"
)

func dispatch(_ *os.File) int {
	fmt.Fprintln(os.Stderr, "E_BIR: this Bee runner needs an embedded pure program")
	return 2
}
