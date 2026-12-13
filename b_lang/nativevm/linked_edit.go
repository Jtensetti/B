//go:build bee_toolchain_v2 && bee_linked && bee_bir && !bee_pure_runner

package main

import (
	"bytes"
	_ "embed"
	"encoding/json"
	"os"
	"slices"
	"strconv"
	"unicode/utf8"
)

//go:embed linked-bir/edit.hive
var birEdit []byte

// A patch is an instruction to a writer. Insist on exact names and unique
// keys, including escaped forms, before passing data to either JSON reader.
func editObject(raw []byte, keys ...string) map[string]json.RawMessage {
	input := json.NewDecoder(bytes.NewReader(raw))
	if first, err := input.Token(); err != nil || first != json.Delim('{') {
		fail("E_EDIT: expected a patch object")
	}
	values := map[string]json.RawMessage{}
	for input.More() {
		token, err := input.Token()
		name, ok := token.(string)
		if err != nil || !ok || !slices.Contains(keys, name) || values[name] != nil {
			fail("E_EDIT: unexpected or duplicate field")
		}
		var value json.RawMessage
		if input.Decode(&value) != nil {
			fail("E_EDIT: invalid field")
		}
		values[name] = value
	}
	if len(values) != len(keys) {
		fail("E_EDIT: missing field")
	}
	return values
}

func editTargets(patch []byte, digest string) map[int]bool {
	if !utf8.Valid(patch) || !json.Valid(patch) || !jsonScalarEscapes(string(patch)) {
		fail("E_EDIT: invalid patch JSON")
	}
	fields := editObject(patch, "schema", "source_sha256", "edits")
	var schema, base string
	var edits []json.RawMessage
	if json.Unmarshal(fields["schema"], &schema) != nil || schema != "bir.edit/1" ||
		json.Unmarshal(fields["source_sha256"], &base) != nil || json.Unmarshal(fields["edits"], &edits) != nil ||
		len(edits) == 0 || len(edits) > 1024 {
		fail("E_EDIT: expected bir.edit/1 and 1 to 1024 edits")
	}
	if base != digest {
		fail("E_STALE: patch refers to a different source snapshot")
	}
	targets := map[int]bool{}
	for _, raw := range edits {
		edit := editObject(raw, "index", "source")
		pos, err := strconv.ParseUint(string(edit["index"]), 10, 32)
		if err != nil || pos >= 1024 || targets[int(pos)] || edit["source"][0] != '"' {
			fail("E_EDIT: invalid or repeated statement replacement")
		}
		targets[int(pos)] = true
	}
	return targets
}

func editJSON(value any) []byte {
	data, err := json.Marshal(value)
	if err != nil {
		fail("E_EDIT: %v", err)
	}
	return data
}

// Mask only the expression of a requested fn or let. The remainder includes
// the ordered declaration list, contracts, types and all untouched bodies.
func editBoundary(comb []byte, targets map[int]bool) ([]byte, []byte) {
	p := loadProgram(comb)
	for i := range targets {
		if i >= len(p.Statements) || (p.Statements[i].Op != "fn" && p.Statements[i].Op != "let") {
			fail("E_EDIT: edits require an existing function or global binding")
		}
		p.Statements[i].Expression = nil
	}
	var index struct {
		Statements []struct{ Direct, Effects []string }
	}
	if err := json.Unmarshal(queryBIR(birIndex, comb), &index); err != nil || len(index.Statements) != len(p.Statements) {
		fail("E_EDIT: inconsistent effect index")
	}
	return editJSON(p), editJSON(index.Statements)
}

func editBIR(exe *os.File, c beeCompiler, file, path string) []byte {
	if !sourcePath(file) {
		fail("E_USAGE: %s", birUsage)
	}
	var original, candidate focusRequest
	var before []byte
	frontend := sourceFrontend{
		defaultEdition: beeCompilerEdition, inputs: c.inputs, compile: original.frontend(c),
		inspect: func(comb []byte) { before = comb },
	}
	buildProject(exe, "check", []string{file}, frontend)
	patch := readFile(path)
	targets := editTargets(patch, original.Hash)
	unchanged, effects := editBoundary(before, targets)
	request := editJSON(struct {
		Source string          `json:"source"`
		Hash   string          `json:"source_sha256"`
		Spans  json.RawMessage `json:"spans"`
		Patch  json.RawMessage `json:"patch"`
	}{original.Source, original.Hash, original.Spans, patch})
	var reply struct{ Schema, Source string }
	if err := json.Unmarshal(queryBIR(birEdit, request), &reply); err != nil || reply.Schema != "bir.candidate/1" || reply.Source == "" {
		fail("E_EDIT: missing candidate source")
	}
	// Recompile the returned bytes without reopening the file. The mapping
	// mode also rejects new imports and generated multi-statement definitions.
	p, _ := candidate.frontend(c)(file, reply.Source, beeCompilerEdition, nil)
	updated, nextEffects := editBoundary(editJSON(p), targets)
	if !bytes.Equal(unchanged, updated) {
		fail("E_EDIT: changed a declaration, contract or unrelated statement")
	}
	if !bytes.Equal(effects, nextEffects) {
		fail("E_EDIT: changed direct or transitive effects")
	}
	return []byte(reply.Source)
}
