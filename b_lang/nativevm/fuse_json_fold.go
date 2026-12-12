package main

import (
	"encoding/json"
	"math/big"
	"reflect"
	"slices"
)

// Stream adjacent typed input, a cardinality assertion and a summary.
// An unproved plan is ignored. The source input is evaluated once.
func (m *machine) tryFusedJSONFold(stmts []stmt, index int) int {
	if len(stmts)-index < 3 {
		return 0
	}
	load, cap, fold := &stmts[index], &stmts[index+1], &stmts[index+2]
	if load.Op != "let" || cap.Op != "assert" || fold.Op != "let" ||
		load.Expression == nil || cap.Expression == nil || fold.Expression == nil {
		return 0
	}
	input, limit, sum := load.Expression, cap.Expression, fold.Expression
	// The reference reader adds a defensive copy at this typed binding.
	// While the row stays inside the proven reduction, it cannot observe
	// that copy. Any type-changing or less specific guard uses the VM.
	guarded := input.Op == "guard"
	if guarded {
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
		limit.Op != "cmp" || limit.Value != "<=" || len(limit.Operands) != 2 ||
		sum.Op != "summarize" || len(sum.Operands) == 0 || !foldReference(sum.Operands[0], load.Name) {
		return 0
	}
	read := input.Operands[0]
	if (read.Op != "core" && read.Op != "builtin") || read.Type != "Text" || read.Value != stdin || len(read.Operands) != 0 {
		return 0
	}
	tally, ceiling := limit.Operands[0], limit.Operands[1]
	if (tally.Op != "core" && tally.Op != "builtin") || tally.Type != "Int" || tally.Value != "len" || len(tally.Operands) != 1 ||
		!foldReference(tally.Operands[0], load.Name) || ceiling.Op != "literal" || ceiling.Type != "Int" {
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
		if i == index+1 || i == index+2 {
			continue
		}
		if foldUses(s.Expression, load.Name) || foldUses(s.Requires, load.Name) || foldUses(s.Ensures, load.Name) {
			return 0
		}
	}
	bound, ok := ceiling.Value.(json.Number)
	if !ok {
		return 0
	}
	maxRows, ok := new(big.Int).SetString(string(bound), 10)
	if !ok {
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
	// Group only predicates proved pure by buildRowPredicate. Keep the
	// output slots in declaration order even when their guards coincide.
	type selection struct {
		condition *expr
		test      rowPredicate
		matched   int64
		sums      []int
	}
	type reduction struct {
		key              string
		field, selection int
		total            big.Int
	}
	var groups []selection
	rows := make([]reduction, 0, len(spec))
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
		x := reduction{key: key, field: -1}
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
			column, ok := e.Value.(string)
			if !ok || column == "" {
				return 0
			}
			x.field = slices.IndexFunc(m.records[item[0]], func(col field) bool {
				return col.Name == column && col.Type == "Int"
			})
			if x.field < 0 {
				return 0
			}
		default:
			return 0
		}
		x.selection = slices.IndexFunc(groups, func(g selection) bool { return reflect.DeepEqual(g.condition, condition) })
		if x.selection < 0 {
			g := selection{condition: condition}
			if condition != nil {
				g.test = buildRowPredicate(condition, binder, 4)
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
	text := m.eval(read, m.global).(string)
	if m.preview && !jsonScalarEscapes(text) {
		fail("E_VALUE: Invalid JSON input: unpaired Unicode surrogate")
	}
	count := int64(0)
	_, _, complete := m.scanTypedJSONRecordsWith(text, typ, func(row *object) bool {
		count++
		for i := range groups {
			g := &groups[i]
			if g.test != nil {
				pass, planned := g.test(row)
				if !planned {
					return false
				}
				if !pass {
					continue
				}
			}
			// No row count can exceed the byte length of its input.
			g.matched++
			for _, slot := range g.sums {
				r := &rows[slot]
				value, ok := row.value(r.field).(*big.Int)
				if !ok || value == nil {
					return false
				}
				r.total.Add(&r.total, value)
			}
		}
		return true
	})
	if !complete {
		// Preserve canonical malformed, wide or differently shaped input
		// handling, including failures before later statements.
		value := m.decodeTypedJSON(text, typ)
		if guarded {
			value = m.guard(value, typ)
		}
		m.global.values[load.Name] = value
		return 1
	}
	if big.NewInt(count).Cmp(maxRows) > 0 {
		fail("E_ASSERT: B assertion failed")
	}
	result := newObject()
	for i := range rows {
		r := &rows[i]
		if r.field < 0 {
			r.total.SetInt64(groups[r.selection].matched)
		}
		result.set(r.key, &r.total)
	}
	m.global.values[fold.Name] = result
	return 3
}

func foldReference(e *expr, name string) bool { return e != nil && e.Op == "name" && e.Value == name }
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
