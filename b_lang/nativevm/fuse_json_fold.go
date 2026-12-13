package main

import (
	"encoding/json"
	"math/big"
	"reflect"
	"slices"
)

// A single reader can reduce a list directly. Check every use before
// touching stdin. A preceding literal cardinality check is optional.
func (m *machine) tryFusedJSONFold(stmts []stmt, index int) int {
	if len(stmts)-index < 2 {
		return 0
	}
	load, fold := &stmts[index], &stmts[index+1]
	consumed := 2
	var maxRows *big.Int
	if fold.Op == "assert" && len(stmts)-index >= 3 {
		maxRows = foldLimit(fold.Expression, load.Name)
		if maxRows == nil {
			return 0
		}
		fold = &stmts[index+2]
		consumed++
	}
	if load.Op != "let" || fold.Op != "let" || load.Expression == nil || fold.Expression == nil {
		return 0
	}
	input, sum := load.Expression, fold.Expression
	// The reference reader adds a defensive copy at this typed binding.
	// While the row stays inside the proven reduction, it cannot observe
	// that copy. Any type-changing or less specific guard uses the VM.
	if input.Op == "guard" {
		if len(input.Operands) != 1 || input.Operands[0] == nil || input.Operands[0].Type != input.Type {
			return 0
		}
		input = input.Operands[0]
	}
	decode, stdin := "builtin_from_json", "stdin_text"
	if m.preview {
		decode, stdin = "builtin_from_json_preview", "stdin_text_preview"
	}
	if input.Op != decode || len(input.Operands) != 1 ||
		sum.Op != "summarize" || len(sum.Operands) == 0 || !foldReference(sum.Operands[0], load.Name) {
		return 0
	}
	read := input.Operands[0]
	if (read.Op != "core" && read.Op != "builtin") || read.Type != "Text" || read.Value != stdin || len(read.Operands) != 0 {
		return 0
	}
	typ, ok := input.Value.(string)
	if !ok || input.Type != typ || sum.Operands[0].Type != typ {
		return 0
	}
	base, item := descriptor(typ)
	if base != "List" || len(item) != 1 || len(m.records[item[0]]) == 0 {
		return 0
	}
	for i, s := range stmts {
		if i > index && i < index+consumed {
			continue
		}
		if foldUses(s.Expression, load.Name) || foldUses(s.Requires, load.Name) || foldUses(s.Ensures, load.Name) {
			return 0
		}
	}
	if _, enum := m.enums[item[0]]; enum {
		return 0
	}
	scanner := newFoldScanner(m.records[item[0]])
	if scanner == nil {
		return 0
	}
	metadata, ok := sum.Value.(map[string]any)
	if !ok {
		return 0
	}
	binder, ok := metadata["binder"].(string)
	if !ok {
		return 0
	}
	spec, ok := metadata["fields"].([]any)
	if !ok || len(spec) == 0 || len(spec) > 32 {
		return 0
	}
	// Equal pure conditions share a selection. Retain the output order.
	var groups []foldSelection
	rows := make([]foldResult, 0, len(spec))
	labels := map[string]bool{}
	for _, term := range spec {
		f, ok := term.([]any)
		if !ok || len(f) != 5 || f[4] != nil {
			return 0
		}
		key, k := f[0].(string)
		op, b := f[1].(string)
		if !k || !b || labels[key] {
			return 0
		}
		labels[key] = true
		x := foldResult{key: key, field: -1}
		var condition *expr
		if f[3] != nil {
			n := numericIndex(f[3])
			if n <= 0 || n >= len(sum.Operands) {
				return 0
			}
			condition = sum.Operands[n]
			if condition == nil {
				return 0
			}
		}
		switch op {
		case "count":
			if f[2] != nil {
				return 0
			}
		case "sum":
			if f[2] == nil {
				return 0
			}
			n := numericIndex(f[2])
			if n <= 0 || n >= len(sum.Operands) {
				return 0
			}
			e := sum.Operands[n]
			if (e.Op != "field" && e.Op != "record_field") || e.Type != "Int" || len(e.Operands) != 1 ||
				!foldReference(e.Operands[0], binder) {
				return 0
			}
			index, ok := scanner.column(e, binder)
			if !ok {
				return 0
			}
			x.field = int(index)
		default:
			return 0
		}
		x.selection = slices.IndexFunc(groups, func(g foldSelection) bool { return reflect.DeepEqual(g.condition, condition) })
		if x.selection < 0 {
			g := foldSelection{condition: condition}
			if condition != nil {
				g.test = scanner.predicate(condition, binder, 8)
				if g.test == nil {
					return 0
				}
			}
			x.selection = len(groups)
			groups = append(groups, g)
		}
		if x.field >= 0 {
			g := &groups[x.selection]
			g.sums = append(g.sums, len(rows))
		}
		rows = append(rows, x)
	}
	plan := recordFold{scanner: scanner, groups: groups, results: rows}
	m.readRecordFold(&plan, item[0])
	if maxRows != nil && big.NewInt(plan.count).Cmp(maxRows) > 0 {
		fail("E_ASSERT: B assertion failed")
	}
	m.global.values[fold.Name] = plan.result()
	return consumed
}

func foldLimit(limit *expr, name string) *big.Int {
	if limit == nil || limit.Op != "cmp" || limit.Value != "<=" || len(limit.Operands) != 2 {
		return nil
	}
	tally, ceiling := limit.Operands[0], limit.Operands[1]
	if tally == nil || ceiling == nil || (tally.Op != "core" && tally.Op != "builtin") || tally.Type != "Int" || tally.Value != "len" || len(tally.Operands) != 1 ||
		!foldReference(tally.Operands[0], name) || ceiling.Op != "literal" || ceiling.Type != "Int" || len(ceiling.Operands) != 0 {
		return nil
	}
	raw, ok := ceiling.Value.(json.Number)
	if !ok {
		return nil
	}
	n, _ := new(big.Int).SetString(string(raw), 10)
	return n
}

func foldReference(e *expr, name string) bool {
	return e != nil && e.Op == "name" && e.Value == name && len(e.Operands) == 0
}
func foldUses(e *expr, name string) bool {
	if foldReference(e, name) {
		return true
	}
	if e != nil {
		for _, arg := range e.Operands {
			if foldUses(arg, name) {
				return true
			}
		}
	}
	return false
}
