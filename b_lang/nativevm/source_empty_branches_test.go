package main

import (
	"bytes"
	"strings"
	"testing"
)

func TestEmptyBranchCollection(t *testing.T) {
	for _, sample := range []struct{ branches, expr string }{
		{`[] else [{"x": true}]`, `"x" in (keys[0] ?? {})`},
		{`{} else {"x": ["x"]}`, `"x" in (keys["x"] ?? [])`},
	} {
		for _, inverse := range []bool{false, true} {
			parts := strings.Split(sample.branches, " else ")
			cond := "off"
			if inverse {
				cond = "not off"
				parts[0], parts[1] = parts[1], parts[0]
			}
			code := "fn has(off: Bool) -> Bool =\n    let keys = if " + cond + " then " + strings.Join(parts, " else ") + "\n    " + sample.expr + "\nprint if has(false) and not has(true) then 1 else 0\n"
			for _, edition := range []string{"0.38", "0.39-preview"} {
				p, links := compileSource("empty.bee", code, edition, nil)
				attach(p, nil, links)
				var out bytes.Buffer
				execute(p, strings.NewReader(""), &out)
				if out.String() != "1\n" {
					t.Errorf("%s: %q", edition, out.String())
				}
			}
		}
	}
}
