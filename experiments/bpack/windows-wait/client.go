package main

import (
	"bufio"
	"fmt"
	"os"
	"path/filepath"
	"runtime"
)

func main() {
	data, err := os.ReadFile(filepath.Join(os.Getenv("BPACK_ROOT"), "instrument.dat"))
	if err != nil {
		os.Exit(2)
	}
	fmt.Println("ready")
	if line, _ := bufio.NewReader(os.Stdin).ReadString('\n'); line != "compute\n" {
		os.Exit(3)
	}
	var total uint64
	for _, v := range data {
		total += uint64(v)
	}
	fmt.Println(total)
	runtime.KeepAlive(data)
	os.Exit(17)
}
