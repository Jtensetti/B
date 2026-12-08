package main

import (
	"bytes"
	"strings"
	"testing"
)

func TestTopLevelFunctionScopeClearsParametersAndRestoresResult(t *testing.T) {
	const code = `let result: Text = "global"
fn contracted(x: Int) -> Int pure ensures result > 0 = x + 1
let added: Int = 9
fn read_result() -> Text = result
fn offset(x: Text) -> Int = tally(x) + added
print contracted(1)
print read_result()
print offset("abc")
`
	for _, edition := range []string{"0.38", "0.39-preview"} {
		source := code
		if edition == "0.39-preview" {
			// Preview's existing pure capture check disallows a global
			// "result" before checking this contract.
			source = strings.Replace(code, "let result: Text = \"global\"\n", "", 1)
			source = strings.Replace(source, "let added:", "let result: Text = \"global\"\nlet added:", 1)
		}
		p, links := compileSource("scope.bee", source, edition, nil)
		attach(p, nil, links)
		var out bytes.Buffer
		execute(p, strings.NewReader(""), &out)
		if out.String() != "2\nglobal\n12\n" {
			t.Fatalf("%s: wrong bindings: %q", edition, out.String())
		}
		for _, bad := range []string{
			"fn hides(x: Int) -> Int = x\nfn lost() -> Int = x\n",
			"fn contracted(x: Int) -> Int pure ensures result > 0 = x+1\nfn lost() -> Int = result\n",
		} {
			_, diagnostic := jsonObservation(func() any { compileSource("lost.bee", bad, edition, nil); return nil })
			if !strings.Contains(diagnostic, "E_NAME") {
				t.Fatalf("%s: leaked previous function local or unexpected diagnostic: %q", edition, diagnostic)
			}
		}
	}
}

// An older edition allows a parameter to shadow a top-level binding.
func TestTopLevelFunctionScopeRestoresLegacyGlobalType(t *testing.T) {
	const code = `let label: Text = "global"
fn take_int(label: Int) -> Int = label
fn take_text() -> Text = label
print take_int(7)
print take_text()
`
	p, links := compileSource("scope.bee", code, "0.38", nil)
	attach(p, nil, links)
	var out bytes.Buffer
	execute(p, strings.NewReader(""), &out)
	if out.String() != "7\nglobal\n" {
		t.Fatalf("wrong bindings: %q", out.String())
	}
}
