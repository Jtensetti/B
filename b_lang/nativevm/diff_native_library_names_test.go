package main

import (
	"reflect"
	"strings"
	"testing"
)

func TestHiveLibraryNamesRequireBothVerifiedReceipts(t *testing.T) {
	hash := strings.Repeat("a", 64)
	for _, flags := range [][]string{
		{"--library-names"},
		{"--library-names", "--expect-before-sha256", hash, "--expect-after-sha256", hash},
		{"--embedded-native", "--library-names", "--expect-before-sha256", hash},
		{"--embedded-native", "--library-names", "--library-names", "--expect-before-sha256", hash, "--expect-after-sha256", hash},
	} {
		var options hiveDiffOptions
		if _, _, valid := options.parse(append(flags, "before.hive", "after.hive")); valid {
			t.Fatalf("accepted ambiguous or unpinned flags: %v", flags)
		}
	}
	var options hiveDiffOptions
	if _, _, valid := options.parse([]string{"--embedded-native", "--library-names",
		"--expect-before-sha256", hash, "--expect-after-sha256", hash, "before.hive", "after.hive"}); !valid {
		t.Fatal("declined a double-pinned embedded comparison")
	}
}

func TestHiveLibraryNameChangesRetainParallelVersions(t *testing.T) {
	before := map[string][]string{"one.so": {"old", "kept", "old"}, "same.so": {"same"}, "removed.so": {"first"}}
	after := map[string][]string{"one.so": {"new", "kept"}, "same.so": {"same"}, "added.so": {"second"}}
	want := []hiveLibraryChange{
		{"added.so", []string{}, []string{"second"}},
		{"one.so", []string{"kept", "old"}, []string{"kept", "new"}},
		{"removed.so", []string{"first"}, []string{}},
	}
	if got := compareHiveLibraryNames(before, after); !reflect.DeepEqual(got, want) {
		t.Fatalf("got %+v, want %+v", got, want)
	}
}
