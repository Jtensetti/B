//go:build bee_go_host

package main

import (
	"bytes"
	"encoding/json"
	gotoken "go/token"
	"io"
	"slices"
	"strconv"
	"strings"
)

const hasGoWorkers = true

type goSignature struct {
	Parameters []string `json:"parameters"`
	Result     string   `json:"result"`
	Required   int      `json:"required"`
}
type goEvidence struct {
	Path       string        `json:"path"`
	Backend    string        `json:"backend"`
	Adapter    string        `json:"adapter"`
	Provenance string        `json:"provenance"`
	Signatures []goSignature `json:"signatures"`
}

type goLinkedEntry struct {
	fn      any
	params  []string
	result  string
	outputs []int
	record  bool
}

type goBindings struct {
	packages map[string]string
	symbols  map[string]goEvidence
	files    map[string]string
	workers  *goWorkers
}

func goWorkerFile(file string) bool {
	if file == "go-stdlib" || file == "go-combined" {
		return true
	}
	n, err := strconv.ParseUint(strings.TrimPrefix(file, "go-"), 10, 32)
	return err == nil && file == "go-"+strconv.FormatUint(n, 10)
}

func goValueType(t string) bool {
	name, args := descriptor(t)
	switch name {
	case "Text", "Bool", "Int", "Float":
		return len(args) == 0
	case "List", "Option":
		return len(args) == 1 && goValueType(args[0])
	case "Dict":
		return len(args) == 2 && args[0] == "Text" && goValueType(args[1])
	case "Record":
		names := map[string]bool{}
		for _, part := range args {
			field, nested := descriptor(part)
			if !gotoken.IsIdentifier(field) || names[field] || len(nested) != 1 || !goValueType(nested[0]) {
				return false
			}
			names[field] = true
		}
		return len(args) > 0
	}
	return false
}

func prepareGoProgram(raw, routes []byte, workers *goWorkers) *program {
	var p program
	decoder := json.NewDecoder(bytes.NewReader(raw))
	decoder.UseNumber()
	require(decoder.Decode(&p) == nil && decoder.Decode(new(any)) == io.EOF, "invalid Go client BIR")
	require(p.Schema == "bir" && p.Version == 2 && p.Rules == 1 && p.Edition == "0.39-preview" &&
		len(p.Modules) == 0 && len(p.Links) == 0 && len(p.Foreign) > 0, "expected unlinked Preview BIR with Go calls")
	// Keep the published BIR reader and its refusal of imports unchanged.
	var wire struct {
		Statements []struct {
			Backend string `json:"backend"`
		} `json:"statements"`
	}
	require(json.Unmarshal(raw, &wire) == nil && len(wire.Statements) == len(p.Statements), "missing Go client metadata")
	b := goBindings{packages: map[string]string{}, symbols: map[string]goEvidence{}, workers: workers}
	require(json.Unmarshal(routes, &b.files) == nil && len(b.files) > 0, "invalid Go worker manifest")
	if linkedGoOnly {
		require(len(p.Foreign) == len(linkedGoRoutes), "linked Go symbol count mismatch")
	}
	for path, file := range b.files {
		if linkedGoOnly {
			require(file == "go-linked" && strings.HasPrefix(path, "go:"), "expected a linked Go route")
			continue
		}
		require(goWorkerFile(file) && ((path == "go-stdlib" && file == "go-stdlib") ||
			(strings.HasPrefix(path, "go:") && file != "go-stdlib")), "invalid Go worker route")
	}
	for _, row := range p.Foreign {
		var item goEvidence
		require(json.Unmarshal(row, &item) == nil && item.Adapter == "go" && item.Backend == "go" &&
			strings.HasPrefix(item.Path, "go:") && len(item.Signatures) == 1, "invalid Go signature evidence")
		require(item.Provenance == "go-metadata" || item.Provenance == "verified-go-host-snapshot", "unsupported Go declaration")
		if linkedGoOnly {
			entry, ok := linkedGoRoutes[item.Path]
			sign := item.Signatures[0]
			require(ok && item.Provenance == "go-metadata" && sign.Result == entry.result &&
				sign.Required == len(entry.params) && slices.Equal(entry.params, sign.Parameters),
				"linked Go signature mismatch")
		}
		_, dup := b.symbols[item.Path]
		require(!dup, "duplicate Go symbol")
		b.symbols[item.Path] = item
	}
	var body []stmt
	seenPackages := make(map[string]bool)
	for i, s := range p.Statements {
		switch s.Op {
		case "import":
			require(wire.Statements[i].Backend == "go" && s.Name != "" && s.Target != "" && b.packages[s.Name] == "", "invalid Go import")
			require(!seenPackages[s.Target], "use one direct import per Go package")
			seenPackages[s.Target] = true
			b.packages[s.Name] = s.Target
		case "foreign":
			_, exists := b.symbols[s.Target]
			require(exists, "unresolved Go declaration")
		default:
			body = append(body, s)
		}
	}
	require(len(b.packages) > 0, "missing Go import")
	for i := range body {
		s := &body[i]
		for _, e := range []*expr{s.Expression, s.Requires, s.Ensures} {
			if e != nil {
				b.bind(e)
			}
		}
	}
	p.Statements = body
	p.Foreign = nil
	checkProgram(&p)
	return &p
}

func (b *goBindings) bind(e *expr) {
	require(e != nil, "missing Go expression")
	require(e.Op != "native_cabi_v1", "native ABI is unavailable in a Go Hive")
	if e.Op == "name" {
		name, _ := e.Value.(string)
		require(b.packages[name] == "", "a Go module must be called directly")
	}
	catching := e.Op == "catch"
	guard := e
	if catching {
		errors, ok := e.Value.([]any)
		require(ok && len(errors) == 1 && errors[0] == "error" && e.Foreign == "" && len(e.Operands) == 1, "unsupported Go error handler")
		guard = e.Operands[0]
		require(guard != nil && e.Type == "Option["+guard.Type+"]", "invalid Go error result")
	}
	if guard.Op == "guard" && len(guard.Operands) == 1 {
		call := guard.Operands[0]
		if call != nil && call.Op == "call" && call.Foreign != "" {
			require(guard.Foreign == "" && guard.Type == call.Type, "expected exact Go result guard")
			b.bindCall(call, catching)
			// The outer Option guard accepts nil only for a provider error.
			// Successful values still cross the original result guard.
			if catching {
				e.Op = "guard"
				e.Value = nil
				e.Operands = guard.Operands
			}
			return
		}
	}
	require(!catching && e.Foreign == "" && e.Op != "attr", "expected a direct typed Go call")
	for _, arg := range e.Operands {
		b.bind(arg)
	}
}

func (b *goBindings) bindCall(e *expr, catching bool) {
	item, ok := b.symbols[e.Foreign]
	require(ok && len(e.Operands) > 0, "missing Go signature")
	sig := item.Signatures[0]
	require(sig.Required == len(sig.Parameters) && len(e.Operands) == 1+sig.Required &&
		e.Type == sig.Result && goValueType(sig.Result), "Go result type or arity disagrees with metadata")
	target := e.Operands[0]
	require(target != nil && target.Op == "attr" && target.Foreign == e.Foreign && len(target.Operands) == 1, "invalid Go call target")
	method, ok := target.Value.(string)
	require(target.Type == "Function" && ok && gotoken.IsIdentifier(method) && gotoken.IsExported(method), "invalid Go method")
	base := target.Operands[0]
	if base != nil && base.Op == "attr" {
		view, ok := base.Value.(string)
		require(ok && (view == "outputs" || view == "nullable") && len(base.Operands) == 1 &&
			base.Foreign == strings.TrimSuffix(e.Foreign, "."+method) && item.Provenance == "go-metadata",
			"invalid Go result view")
		method = view + "." + method
		base = base.Operands[0]
	}
	require(base != nil && base.Op == "name" && base.Type == "Module" && len(base.Operands) == 0 && base.Foreign == "", "invalid Go package reference")
	alias, _ := base.Value.(string)
	path, found := b.packages[alias]
	require(found && e.Foreign == "go:"+path+"."+method, "Go route disagrees with import")
	key := "go:" + path
	if item.Provenance == "verified-go-host-snapshot" {
		key = "go-stdlib"
	}
	file, ok := b.files[key]
	require(ok, "missing worker for Go call")
	for i, t := range sig.Parameters {
		arg := e.Operands[i+1]
		require(goValueType(t) && arg != nil && arg.Op == "guard" && arg.Type == t && len(arg.Operands) == 1, "missing typed Go argument")
		b.bind(arg)
	}
	linked := linkedGoRoutes[e.Foreign]
	e.Foreign = ""
	e.Operands[0] = &expr{Op: "literal", Type: "Function"}
	workers := b.workers
	e.Value = &goInvocation{invoke: func(m *machine, args []any) any {
		var result any
		var problem string
		if linkedGoOnly {
			var err error
			result, err = invokeLinkedGo(linked.fn, args, linked.outputs, linked.record)
			if err != nil {
				problem = "Go " + path + "." + method + ": " + err.Error()
			}
		} else {
			result, problem = workers.call(path, method, file, args)
		}
		if problem != "" {
			if catching {
				return nil
			}
			fail("B run: %s", problem)
		}
		if catching {
			// A successful nil result must still satisfy the inner type.
			// Only a reported Go error maps to the outer Option's none.
			return m.guard(result, sig.Result)
		}
		return result
	}}
}
