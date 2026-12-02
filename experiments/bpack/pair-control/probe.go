package main

import (
	"bufio"
	"crypto/sha256"
	"fmt"
	"os"
)

func main() {
	fmt.Println("digest-ready")
	if line, err := bufio.NewReader(os.Stdin).ReadString('\n'); err != nil || line != "compute\n" {
		os.Exit(2)
	}
	var block [65536]byte
	for i := range block {
		block[i] = byte(i)
	}
	hash := sha256.New()
	for i := 0; i < 1024; i++ {
		hash.Write(block[:])
	}
	fmt.Printf("%x\n", hash.Sum(nil))
}
