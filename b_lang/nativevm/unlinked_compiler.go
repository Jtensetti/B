//go:build bee_toolchain_v2 && !bee_linked && !bee_pure_runner

package main

// Development drivers require an explicitly provisioned compiler.
var releaseCompiler []byte
