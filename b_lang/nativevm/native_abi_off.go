//go:build !bee_native_cabi || !linux || (!amd64 && !arm64) || !cgo

package main

import "os"

type nativePlanCache struct{}

func (*machine) repeatedIntegerSum(*expr, *scope, string, int) any { return nil }

func (*nativePlanCache) invoke(*expr, []any) any {
	fail("E_NATIVE_ABI: a Bee engine built with the native C ABI feature is required")
	return nil
}

func checkNativeCall(*expr) {
	fail("E_NATIVE_ABI: a Bee engine built with the native C ABI feature is required")
}

func buildNativeHive(*os.File, []string) int {
	fail("E_NATIVE_ABI: build bvm with bee_native_cabi, cgo, and Linux amd64 or arm64")
	return 1
}

func embeddedNativeHive(*os.File) bool { return false }

func runEmbeddedNativeHive(*os.File, []string) int {
	fail("E_NATIVE_ABI: a Bee engine built with the native C ABI feature is required")
	return 1
}

const nativeExampleCommand = "__bee_native_example"

func runNativeExample([]string) int {
	fail("E_NATIVE_ABI: a Bee engine built with the native C ABI feature is required")
	return 1
}
