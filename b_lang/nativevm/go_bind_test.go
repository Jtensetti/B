//go:build bee_go_host

package main

import (
	"bytes"
	"strings"
	"testing"
)

const goTestRoutes = `{"go:sample":"go-0"}`
const goTestProgram = `{
 "schema":"bir","version":2,"execution_rules":1,"language_edition":"0.39-preview",
 "foreign_symbols":[{"path":"go:sample.Failure","backend":"go","adapter":"go","provenance":"go-metadata",
    "signatures":[{"parameters":[],"required":0,"result":"Int"}]}],
 "statements":[
 {"op":"import","name":"m","backend":"go","target":"sample"},
 {"op":"foreign","target":"go:sample.Failure"},
 {"op":"print","expression":{"op":"catch","value":["error"],"type":"Option[Int]","operands":[
   {"op":"guard","type":"Int","operands":[
    {"op":"call","type":"Int","foreign":"go:sample.Failure","operands":[
     {"op":"attr","value":"Failure","type":"Function","foreign":"go:sample.Failure","operands":[
      {"op":"name","type":"Module","value":"m"}]}]}]}]}}]}`

func TestGoBindingRejectsAmbiguousAndUndeclaredCalls(t *testing.T) {
	w := newGoWorkers(t.TempDir())
	defer w.close()
	// A regular BIR load must reject this even in the tagged build.
	expectGoFault(t, "standalone", func() { loadProgram([]byte(goTestProgram)) })
	for _, pair := range [][2]string{
		{`"version":2`, `"version":3`},
		{`"0.39-preview"`, `"0.38"`},
		{`"adapter":"go"`, `"adapter":"js"`},
		{`"provenance":"go-metadata"`, `"provenance":"user-declaration"`},
		{`"result":"Int"`, `"result":"Text"`},
		{`"value":"Failure"`, `"value":"Other"`},
		{`"value":"m"`, `"value":"alias"`},
		{`"value":["error"]`, `"value":["other"]`},
		{`"op":"guard"`, `"op":"native_cabi_v1"`},
		{`"target":"sample"`, `"target":"other"`},
		{`"parameters":[]`, `"parameters":["Bool"]`},
	} {
		raw := strings.Replace(goTestProgram, pair[0], pair[1], 1)
		if raw == goTestProgram {
			t.Fatal("ineffective fixture edit")
		}
		expectGoFault(t, "E_BIR:", func() { prepareGoProgram([]byte(raw), []byte(goTestRoutes), w) })
	}
	for _, routes := range []string{`{}`, `{"go:sample":"../go-0"}`, `{"go:sample":"go-stdlib"}`, `{"go:other":"go-0"}`} {
		expectGoFault(t, "E_BIR:", func() { prepareGoProgram([]byte(goTestProgram), []byte(routes), w) })
	}
	prepareGoProgram([]byte(goTestProgram), []byte(goTestRoutes), w)
	if len(w.active) != 0 {
		t.Fatal("validation executed a worker")
	}
}

func TestGoBindingDoesNotCatchInvalidSuccess(t *testing.T) {
	w := goTestWorkers(t)
	var out bytes.Buffer
	p := prepareGoProgram([]byte(goTestProgram), []byte(goTestRoutes), w)
	execute(p, strings.NewReader(""), &out)
	if out.String() != "None\n" {
		t.Fatalf("failure should be none, got %q", out.String())
	}
	malformed := strings.ReplaceAll(goTestProgram, "Failure", "SuccessNil")
	p = prepareGoProgram([]byte(malformed), []byte(goTestRoutes), w)
	expectGoFault(t, "expected Int", func() { execute(p, strings.NewReader(""), &out) })
}
