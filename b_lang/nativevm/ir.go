// B's standalone interpreter reads the published JSON BIR wire format.
package main

import (
	"bytes"
	"encoding/json"
	"fmt"
	"io"
	"math/big"
)

type expr struct {
	selection *packedSummaryPlan // Preview-only shape, no input values or results
	record    *recordLayout      // private ordered layout for a small named record
	delete    *asciiDeletePlan   // private execution plan, never serialized
	site      *callSite          // source-only; never serialized in Comb
	exact     *big.Rat           // compile-time value of a folded physical quantity
	Op        string             `json:"op"`
	Type      string             `json:"type,omitempty"`
	Value     any                `json:"value,omitempty"`
	Operands  []*expr            `json:"operands,omitempty"`
	Foreign   string             `json:"foreign,omitempty"`
}
type field struct {
	Name string `json:"name"`
	Type string `json:"type"`
}
type stmt struct {
	API        []string `json:"api_types,omitempty"`
	Op         string   `json:"op"`
	Name       string   `json:"name,omitempty"`
	Type       string   `json:"type,omitempty"`
	Target     string   `json:"target,omitempty"`
	Parameters []field  `json:"parameters,omitempty"`
	Expression *expr    `json:"expression,omitempty"`
	Requires   *expr    `json:"requires,omitempty"`
	Ensures    *expr    `json:"ensures,omitempty"`
}
type record struct {
	sourceFile string  // source-only record scope, excluded from BIR and Comb
	APIName    string  `json:"api_name,omitempty"`
	API        []field `json:"api_fields,omitempty"`
	Name       string  `json:"name"`
	Fields     []field `json:"fields"`
}
type enumVariant struct {
	Name   string  `json:"name"`
	Fields []field `json:"fields"`
}
type enumDecl struct {
	Name     string        `json:"name"`
	Variants []enumVariant `json:"variants"`
}
type program struct {
	ConsumerExamples []json.RawMessage   `json:"consumer_examples,omitempty"`
	Schema           string              `json:"schema"`
	Version          int                 `json:"version"`
	LegacyParameters bool                `json:"legacy_parameters,omitempty"`
	Rules            int                 `json:"execution_rules,omitempty"`
	Edition          string              `json:"language_edition,omitempty"`
	Statements       []stmt              `json:"statements"`
	Records          []record            `json:"records,omitempty"`
	Enums            []enumDecl          `json:"enums,omitempty"`
	Foreign          []json.RawMessage   `json:"foreign_symbols,omitempty"`
	Modules          map[string]*program `json:"modules,omitempty"`
	Links            map[string]string   `json:"links,omitempty"`
}
type fault struct{ msg string }

func fail(format string, values ...any) { panic(fault{fmt.Sprintf(format, values...)}) }
func require(ok bool, msg string) {
	if !ok {
		fail("E_BIR: %s", msg)
	}
}

func loadProgram(raw []byte) *program {
	d := json.NewDecoder(bytes.NewReader(raw))
	d.UseNumber()
	var p program
	if err := d.Decode(&p); err != nil {
		fail("E_BIR: %v", err)
	}
	if d.Decode(new(any)) != io.EOF {
		fail("E_BIR: unexpected data after program")
	}
	checkProgram(&p)
	return &p
}

func checkProgram(p *program) {
	checkProgramLinks(p, false)
}

// Loading an existing Comb preserves its original link checks. Publication
// also checks the reference compiler's input operations in nested modules.
func checkProgramLinks(p *program, publishing bool) {
	require(p.Schema == "bir" && (p.Version == 1 || p.Version == 2 || p.Version == 3), "unsupported BIR format")
	require(len(p.ConsumerExamples) == 0 || p.Version == 3, "consumer examples require linked BIR")
	require(!p.LegacyParameters || p.Version == 3, "legacy parameter rules require linked BIR")
	if p.Version == 3 || len(p.Modules) != 0 || len(p.Links) != 0 {
		require(p.Version == 3, "linked modules require BIR 3")
		checkLinks(p, publishing)
	}
	// 0 is the historical wire default; 1 freezes the modern value rules;
	// 2 preserves the original validating-only Float guard of B 0.1.
	require(p.Rules >= 0 && p.Rules <= 2, "unsupported execution rules")
	require(p.Statements != nil, "missing statements")
	require(len(p.Foreign) == 0, "standalone programs cannot require a foreign host")
	for i := range p.Statements {
		s := &p.Statements[i]
		switch s.Op {
		// A local import marker records provenance; its declarations are already inlined.
		case "unit", "currency", "record", "enum", "permit", "probe", "import_b":
		case "let", "print", "assert", "fn", "example_check":
			require(s.Expression != nil, "missing statement expression")
		case "import", "foreign", "expect":
			fail("E_FOREIGN: %s requires a library host", s.Op)
		case "style", "state", "action", "view":
			fail("E_BACKEND: %s requires the web target (b build --target web)", s.Op)
		default:
			fail("E_BIR: unknown statement %q", s.Op)
		}
		for _, e := range []*expr{s.Expression, s.Requires, s.Ensures} {
			if e != nil {
				validateEdition(e, p.Edition == "0.39-preview")
			}
		}
	}
}

func validate(e *expr) { validateEdition(e, false) }

func validateEdition(e *expr, preview bool) {
	require(e != nil, "missing operand")
	require(e.Foreign == "", "unexpected foreign operation")
	n := len(e.Operands)
	switch e.Op {
	case "native_cabi_v1":
		checkNativeCall(e)
	case "literal", "name":
		require(n == 0, "unexpected operands")
	case "guard", "neg", "not", "record_field", "field", "builtin_from_json", "builtin_from_json_preview":
		require(n == 1, "expected one operand")
	case "add", "sub", "mul", "div", "mod", "cmp", "and", "or", "coalesce", "bind", "let_expr", "lookup", "index", "contains", "dict_key_contains_preview", "history_count":
		require(n == 2, "expected two operands")
	case "conditional":
		require(n == 3, "expected three operands")
	case "list_comp", "example":
		require(n == 2 || n == 3, "expected two or three operands")
	case "dict":
		require(n%2 == 0, "dictionary needs key/value pairs")
	case "core", "builtin":
		name, ok := e.Value.(string)
		arity, known := wordArity[name]
		require(ok && known && (preview || !colorWord(name)) && n >= arity.min && n <= arity.max, "unknown core operation or invalid arity")
	case "list", "record", "record_make", "enum_make":
	case "each", "summarize", "record_with", "call", "match":
		require(n > 0, "missing source or target")
	case "attr", "catch":
		fail("E_FOREIGN: this operation needs a library host")
	default:
		fail("E_BIR: unknown expression %q", e.Op)
	}
	for _, child := range e.Operands {
		validateEdition(child, preview)
	}
	e.delete = planASCIIDeletes(e)
	e.record = planRecordLayout(e)
	if preview && e.Op == "summarize" {
		e.selection = planPackedSummary(e)
	}
}
