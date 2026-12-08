package main

import (
	"fmt"
	"testing"
)

func TestRecoveryTreeBoundsAndPrefix(t *testing.T) {
	files := map[string]bundleFile{
		"data/read.txt": {Size: 3}, "data-extra/lookalike": {Size: maxExportTreeBytes},
		"data/single": {Size: maxExportTreeBytes - 3},
	}
	got, err := recoveryTreeMembers("data", files)
	if err != nil || len(got) != 2 {
		t.Fatalf("tree selection: %v, %v", got, err)
	}
	files["data/limit"] = bundleFile{Size: 1}
	if _, err := recoveryTreeMembers("data", files); err == nil {
		t.Fatal("accepted oversized export")
	}
	files = map[string]bundleFile{}
	for i := 0; i <= maxExportTreeMembers; i++ {
		files[fmt.Sprintf("data/member_%d", i)] = bundleFile{Size: 1}
	}
	if _, err := recoveryTreeMembers("data", files); err == nil {
		t.Fatal("accepted too many members")
	}
	if _, err := recoveryTreeMembers("dat", files); err == nil {
		t.Fatal("accepted an empty tree")
	}
}
