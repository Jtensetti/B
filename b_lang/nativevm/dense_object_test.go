package main

import (
	"fmt"
	"testing"
)

func TestDenseRecordsOwnOneAllocation(t *testing.T) {
	var saved *object
	for n := 1; n <= maxDenseFields; n++ {
		keys := make([]string, n+1)
		for i := range keys {
			keys[i] = fmt.Sprintf("c%d", i)
		}
		allocs := testing.AllocsPerRun(30, func() { saved = newTypedObject(keys[:n]) })
		if allocs != 1 {
			t.Errorf("%d fields: got %.0f allocations, want 1", n, allocs)
		}
		row := saved
		if len(row.slots()) != n || cap(row.slots()) != n {
			t.Fatalf("%d: visible spare cells", n)
		}
		row.setTyped(n-1, "last")
		clone := row.copy()
		row.set(keys[n-1], nil)
		row.set("extra", false)
		if clone.value(n-1) != "last" || row.value(n-1) != nil || clone.slots() == nil || len(clone.keys) != n || row.slots() != nil || keys[n] == "extra" {
			t.Fatalf("%d: copy or extension corrupted a row or schema", n)
		}
	}
}
