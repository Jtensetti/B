//go:build !bee_experiment_zlib || !linux || !cgo

package main

func experimentalWord(string, []any) (any, bool) { return nil, false }
