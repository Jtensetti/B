//go:build bee_pure_runner && bee_go_host

package main

import (
	"encoding/json"
	"os"
	"path/filepath"
)

// This runner is only packaged for a host-specific Hive. Ordinary BIR
// loaders never resolve native executables from the input program.
func dispatch(_ *os.File) int {
	args := os.Args[1:]
	check := len(args) == 3 && args[0] == "--check"
	if check {
		args = args[1:]
	}
	if len(args) != 2 || filepath.Base(args[0]) != "program.bir" ||
		filepath.Base(args[1]) != "hosts.json" || filepath.Base(filepath.Dir(args[1])) != "hosts" {
		fail("E_USAGE: bee-go-runner [--check] program.bir hosts/hosts.json")
	}
	workers := newGoWorkers(filepath.Dir(args[1]))
	defer workers.close()
	routes := readFile(args[1])
	p := prepareGoProgram(readFile(args[0]), routes, workers)
	var files map[string]string
	require(json.Unmarshal(routes, &files) == nil, "invalid Go worker manifest")
	for _, file := range files {
		if linkedGoOnly {
			// prepareGoProgram already verified the closed table.
			continue
		}
		info, err := os.Lstat(filepath.Join(workers.root, file))
		require(err == nil && info.Mode().IsRegular() && info.Mode().Perm()&0111 != 0, "missing or non-executable Go worker")
	}
	if !check {
		execute(p, os.Stdin, os.Stdout)
	}
	return 0
}
