package main

import (
	"bytes"
	"strings"
	"testing"
)

func TestLocalMembershipDiagnostic(t *testing.T) {
	const head = "fn check(n: Int) -> Bool =\n    let hit = n in [1,2]\n"
	for _, edition := range []string{"0.38", "0.39-preview"} {
		for _, tail := range []string{"    hit\n", "    let other = true\n    hit and other\n"} {
			_, msg := jsonObservation(func() any { compileSource("check.bee", head+tail, edition, nil); return nil })
			if !strings.Contains(msg, "E_SOURCE: check.bee:2:17:") || !strings.Contains(msg, "(value in collection)") || !strings.Contains(msg, "hit") {
				t.Errorf("%s: wrong binding diagnostic: %s", edition, msg)
			}
		}
		for _, tail := range []string{"\n    unknown\n", "    print 1\n    unknown\n", "unknown\n"} {
			_, msg := jsonObservation(func() any { compileSource("check.bee", head+tail, edition, nil); return nil })
			if !strings.Contains(msg, "unsupported source statement") || strings.Contains(msg, "membership") {
				t.Errorf("%s: misleading diagnostic: %s", edition, msg)
			}
		}
	}
}

func TestLocalMembershipPreservesLetBody(t *testing.T) {
	const code = `fn member(n: Int) -> Bool =
    let hit = (n in [1,2])
    hit
fn singleton(n: Int) -> List[Int] =
    let x = n in [x]
print if member(1) and not member(3) then singleton(9)[0] ?? 0 else 0
`
	for _, edition := range []string{"0.38", "0.39-preview"} {
		p, links := compileSource("check.bee", code, edition, nil)
		attach(p, nil, links)
		var out bytes.Buffer
		execute(p, strings.NewReader(""), &out)
		if out.String() != "9\n" {
			t.Errorf("%s: wrong binding: %q", edition, out.String())
		}
	}
}
