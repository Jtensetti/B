package main

import (
	"encoding/json"
	"math/big"
)

// A conservative experiment for adjacent read, row-cap check and summary.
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
	if input.Op != "builtin_from_json_preview" || len(input.Operands) != 1 ||
		limit.Op != "cmp" || limit.Value != "<=" || len(limit.Operands) != 2 ||
		sum.Op != "summarize" || len(sum.Operands) == 0 || !foldReference(sum.Operands[0], load.Name) {
		return 0
	}
	read := input.Operands[0]
	if (read.Op != "core" && read.Op != "builtin") || read.Type != "Text" || read.Value != "stdin_text_preview" || len(read.Operands) != 0 {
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
	type reduction struct {
		key, field string
		guard      rowPredicate
		total      *big.Int
	}
	rows := make([]reduction, 0, len(spec))
	labels := map[string]bool{}
	for _, item := range spec {
		f, ok := item.([]any)
		if !ok || len(f) != 5 {
			return 0
		}
		key, k := f[0].(string)
		op, b := f[1].(string)
		if !k || !b || labels[key] {
			return 0
		}
		labels[key] = true
		x := reduction{key: key, total: new(big.Int)}
		if f[3] != nil {
			n := numericIndex(f[3])
			if n <= 0 || n >= len(sum.Operands) {
				return 0
			}
			x.guard = buildRowPredicate(sum.Operands[n], binder, 4)
			if x.guard == nil {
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
			field, ok := e.Value.(string)
			if !ok || field == "" {
				return 0
			}
			x.field = field
		default:
			return 0
		}
		rows = append(rows, x)
	}
	text := m.eval(read, m.global).(string)
	if !jsonScalarEscapes(text) {
		fail("E_VALUE: Invalid JSON input: unpaired Unicode surrogate")
	}
	count := int64(0)
	one := big.NewInt(1)
	_, _, complete := m.scanTypedJSONRecordsWith(text, typ, func(row *object) bool {
		count++
		for i := range rows {
			r := &rows[i]
			if r.guard != nil {
				pass, planned := r.guard(row)
				if !planned {
					return false
				}
				if !pass {
					continue
				}
			}
			if r.field == "" {
				r.total.Add(r.total, one)
				continue
			}
			value, found := row.lookup(r.field)
			n, ok := value.(*big.Int)
			if !found || !ok || n == nil {
				return false
			}
			r.total.Add(r.total, n)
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
	for _, r := range rows {
		result.set(r.key, r.total)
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
