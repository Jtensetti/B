// A successful connection or Python child exits zero. Exit 41 means the OS denied the operation.
package main

import (
	"fmt"
	"net"
	"os"
	"os/exec"
	"time"
)

func main() {
	if len(os.Args) != 3 {
		os.Exit(2)
	}
	var err error
	switch os.Args[1] {
	case "connect":
		var conn net.Conn
		conn, err = net.DialTimeout("tcp4", os.Args[2], 5*time.Second)
		if err == nil {
			conn.Close()
		}
	case "spawn":
		child := exec.Command(os.Args[2], "-c", "pass")
		child.Stdin, child.Stdout, child.Stderr = os.Stdin, os.Stdout, os.Stderr
		err = child.Run()
	default:
		os.Exit(2)
	}
	if err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(41)
	}
}
