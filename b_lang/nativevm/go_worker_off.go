//go:build !bee_go_host

package main

// Compile out hosted dispatch in ordinary BVM, Bee and pure runners.
const hasGoWorkers = false
