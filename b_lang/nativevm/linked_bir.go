//go:build bee_toolchain_v2 && bee_linked && bee_bir && !bee_pure_runner

package main

import (
	"bytes"
	_ "embed"
	"encoding/json"
	"os"
)

// These four programs are built in a private staging tree, before signing.
// The host transports bytes. Only the embedded tools execute during analysis.
//
//go:embed linked-bir/index.hive
var birIndex []byte

//go:embed linked-bir/compact.hive
var birCompact []byte

//go:embed linked-bir/expand.hive
var birExpand []byte

//go:embed linked-bir/impact.hive
var birImpact []byte

const birUsage = "bee bir index|rows SOURCE.bee|FILE.comb | bir impact SOURCE.bee|FILE.comb NAME... | bir expand ROWS.json"

func init() {
	beeUsage += " | " + birUsage
	birCommand = inspectBIR
}

func queryBIR(tool, input []byte) []byte {
	raw, err := decodeCompact(bytes.NewReader(tool), int64(len(tool)))
	if err != nil || len(raw) == 0 {
		fail("E_TOOLCHAIN: invalid embedded BIR tool")
	}
	var buf bytes.Buffer
	execute(compilerProgram(raw), bytes.NewReader(input), &buf)
	out := buf.Bytes()
	require(len(out) > 0 && out[len(out)-1] == '\n' && bytes.Count(out, []byte{'\n'}) == 1 && json.Valid(out), "invalid BIR tool response")
	return out
}

func inspectBIR(exe *os.File, args []string, compilerBytes func() []byte) int {
	if len(args) < 2 || (args[0] == "impact" && len(args) < 3) || (args[0] != "impact" && len(args) != 2) {
		fail("E_USAGE: %s", birUsage)
	}
	action, file := args[0], args[1]
	var out []byte
	switch action {
	case "expand":
		out = queryBIR(birExpand, readFile(file))
	case "index", "rows", "impact":
		inspect := func(comb []byte) { out = queryBIR(birIndex, comb) }
		switch {
		case combPath(file):
			inspect(readFile(file))
		case sourcePath(file):
			c := beeCompiler{program: compilerProgram(compilerBytes()), inputs: map[string]bool{}}
			frontend := sourceFrontend{inspect: inspect, defaultEdition: beeCompilerEdition, compile: c.compile, inputs: c.inputs}
			buildProject(exe, "check", []string{file}, frontend)
		default:
			fail("E_USAGE: %s", birUsage)
		}
		if action == "rows" {
			out = queryBIR(birCompact, out)
		} else if action == "impact" {
			payload, err := json.Marshal(struct {
				Index   json.RawMessage `json:"index"`
				Changed []string        `json:"changed"`
			}{out, args[2:]})
			if err != nil {
				fail("E_BIR: %v", err)
			}
			out = queryBIR(birImpact, payload)
		}
	default:
		fail("E_USAGE: %s", birUsage)
	}
	if _, err := os.Stdout.Write(out); err != nil {
		fail("E_IO: %v", err)
	}
	return 0
}
