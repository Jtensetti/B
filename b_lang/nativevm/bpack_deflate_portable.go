//go:build !bpack_static_deflate || !cgo

package main

func newIndexedInflater(buf []byte) indexedInflater { return newGoIndexedInflater(buf) }
