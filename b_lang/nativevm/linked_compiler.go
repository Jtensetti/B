//go:build bee_toolchain_v2 && bee_linked && !bee_pure_runner

package main

import _ "embed"

// The release builder stages this compact Hive in a private module copy.
// Linking before signing keeps the compiler inside the signed executable.
// The additional tag prevents bvm from treating this as an empty runner.
//
//go:embed linked-compiler.hive
var releaseCompiler []byte
