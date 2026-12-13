//go:build bee_toolchain_v2 && bee_linked && bee_bir && !bee_pure_runner

package main

import (
	"bytes"
	"crypto/sha256"
	_ "embed"
	"encoding/hex"
	"encoding/json"
	"os"
	"strings"
	"unicode/utf8"
)

// These programs are built in a private staging tree, before signing.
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

//go:embed linked-bir/focus.hive
var birFocus []byte

const birUsage = "bee bir index|rows SOURCE.bee|FILE.comb | bir impact SOURCE.bee|FILE.comb NAME... | bir expand ROWS.json | bir focus SOURCE.bee NAME... | bir edit SOURCE.bee PATCH.json"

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

// Bound to one read of the source. Never combine a previously saved graph
// with current text, nor use imported library ranges as local line numbers.
type focusRequest struct {
	Source string          `json:"source"`
	Hash   string          `json:"source_sha256"`
	Spans  json.RawMessage `json:"spans"`
	Impact json.RawMessage `json:"impact"`
}

func (q *focusRequest) frontend(c beeCompiler) func(string, string, string, map[string]*program) (*program, map[string]string) {
	return func(file, source, edition string, libs map[string]*program) (*program, map[string]string) {
		body := strings.TrimPrefix(source, "\ufeff")
		if len(libs) != 0 || !utf8.ValidString(source) || reservedCompilerInput(body) {
			fail("E_SPANS: expected a standalone UTF-8 source")
		}
		raw := c.invoke("@bee-spans/1\n" + body)
		var response struct {
			Schema string          `json:"schema"`
			Comb   json.RawMessage `json:"comb"`
			Spans  json.RawMessage `json:"spans"`
			Error  string          `json:"error"`
		}
		if err := json.Unmarshal(raw, &response); err != nil {
			fail("E_SPANS: invalid compiler reply")
		}
		if response.Error != "" {
			c.decode(file, body, raw) // propagates the compiler diagnostic
			fail("E_SPANS: unexpected compiler diagnostic")
		}
		if response.Schema != "bir.spans/1" || len(response.Spans) == 0 || len(response.Comb) == 0 {
			fail("E_SPANS: compiler did not provide a source map")
		}
		p, _ := c.decode(file, body, response.Comb)
		var spans [][]int
		if err := json.Unmarshal(response.Spans, &spans); err != nil || len(spans) != len(p.Statements) {
			fail("E_SPANS: inconsistent statement count")
		}
		digest := sha256.Sum256([]byte(source))
		q.Source, q.Hash, q.Spans = source, hex.EncodeToString(digest[:]), response.Spans
		return p, nil
	}
}

func inspectBIR(exe *os.File, args []string, compilerBytes func() []byte) int {
	query := len(args) > 0 && (args[0] == "impact" || args[0] == "focus")
	edit := len(args) > 0 && args[0] == "edit"
	if (query && len(args) < 3) || (edit && len(args) != 3) || (!query && !edit && len(args) != 2) {
		fail("E_USAGE: %s", birUsage)
	}
	action, file := args[0], args[1]
	var out []byte
	switch action {
	case "edit":
		c := beeCompiler{program: compilerProgram(compilerBytes()), inputs: map[string]bool{}}
		out = editBIR(exe, c, file, args[2])
	case "expand":
		out = queryBIR(birExpand, readFile(file))
	case "index", "rows", "impact", "focus":
		var focus focusRequest
		inspect := func(comb []byte) { out = queryBIR(birIndex, comb) }
		switch {
		case combPath(file) && action != "focus":
			inspect(readFile(file))
		case sourcePath(file):
			c := beeCompiler{program: compilerProgram(compilerBytes()), inputs: map[string]bool{}}
			frontend := sourceFrontend{inspect: inspect, defaultEdition: beeCompilerEdition, compile: c.compile, inputs: c.inputs}
			if action == "focus" {
				frontend.compile = focus.frontend(c)
			}
			buildProject(exe, "check", []string{file}, frontend)
		default:
			fail("E_USAGE: %s", birUsage)
		}
		if action == "rows" {
			out = queryBIR(birCompact, out)
		} else if query {
			payload, err := json.Marshal(struct {
				Index   json.RawMessage `json:"index"`
				Changed []string        `json:"changed"`
			}{out, args[2:]})
			if err != nil {
				fail("E_BIR: %v", err)
			}
			out = queryBIR(birImpact, payload)
			if action == "focus" {
				focus.Impact = out
				request, err := json.Marshal(focus)
				if err != nil {
					fail("E_SPANS: %v", err)
				}
				out = queryBIR(birFocus, request)
			}
		}
	default:
		fail("E_USAGE: %s", birUsage)
	}
	if _, err := os.Stdout.Write(out); err != nil {
		fail("E_IO: %v", err)
	}
	return 0
}
