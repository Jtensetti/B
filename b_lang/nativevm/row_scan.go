package main

// Compile bounded, pure, rectangular list recurrences. The driver consumes
// two lists, the tail call advances a row, and a cons builder fills it.
// This is an execution plan only. No change to source, Comb or edition rules.
type rowScan struct {
	driver, rows, cells *stmt
	top, side           int64
	same, different     rowForm
}

func rowUnguard(e *expr, typ string) *expr {
	if e.Op == "guard" && e.Type == typ {
		return e.Operands[0]
	}
	return e
}

func emptyRow(e *expr) bool { return e.Op == "list" && len(e.Operands) == 0 }

func rowCons(e *expr) (*expr, *expr) {
	if e.Op == "add" && e.Operands[0].Op == "list" && len(e.Operands[0].Operands) == 1 {
		return e.Operands[0].Operands[0], e.Operands[1]
	}
	return nil, nil
}

func rowCallTo(e *expr, name string, n int) bool {
	return e.Op == "call" && len(e.Operands) == n+1 && rowName(e.Operands[0], name)
}

func rowLoop(e *expr, index, list string) bool {
	if e.Op != "conditional" {
		return false
	}
	test := e.Operands[0]
	return test.Op == "cmp" && test.Value == ">" && rowName(test.Operands[0], index) && rowLen(test.Operands[1], list)
}

func rowShadows(f *stmt, key string) bool {
	for _, p := range f.Parameters {
		if p.Name == key {
			return true
		}
	}
	return false
}

// Resolve in the defining module. Serialized BIR need not have passed the
// source checker's shadowing, type, contract or purity checks.
func (m *machine) rowSignature(f *stmt, result string, params ...string) bool {
	if f == nil || f.Op != "fn" || f.Expression == nil || f.Name == "" || f.Type != result ||
		f.Requires != nil || f.Ensures != nil || len(f.Parameters) != len(params) ||
		m.global.values[f.Name] != f {
		return false
	}
	if _, linked := m.links[f.Name]; linked {
		return false
	}
	for i, p := range f.Parameters {
		if p.Type != params[i] || p.Name == "" || p.Name == f.Name {
			return false
		}
		for _, q := range f.Parameters[:i] {
			if p.Name == q.Name {
				return false
			}
		}
	}
	return true
}

func (m *machine) rowCallee(owner *stmt, call *expr) *stmt {
	if call == nil || call.Op != "call" || len(call.Operands) == 0 || call.Operands[0].Op != "name" {
		return nil
	}
	name, _ := call.Operands[0].Value.(string)
	if name == "" || rowShadows(owner, name) {
		return nil
	}
	f, _ := m.global.values[name].(*stmt)
	if f == nil || f.Name != name || len(call.Operands) != len(f.Parameters)+1 {
		return nil
	}
	return f
}

// Accept a boundary of zero, index or index * small signed literal.
func rowScale(e *expr, key string, length bool) (int64, bool) {
	if rowNumber(e, 0) {
		return 0, true
	}
	step := int64(1)
	if e.Op == "mul" {
		n, ok := rowLiteral(e.Operands[1])
		if !ok {
			return 0, false
		}
		e, step = e.Operands[0], n
	}
	if length {
		return step, rowLen(e, key)
	}
	return step, rowName(e, key)
}

func rowBinder(e *expr) string {
	if len(e.Operands) != 2 {
		return ""
	}
	if e.Op == "list_comp" {
		key, _ := e.Value.(string)
		return key
	}
	if e.Op == "each" {
		spec, _ := e.Value.(map[string]any)
		keys, _ := spec["binders"].([]any)
		if spec["shape"] == "list" && len(keys) == 1 {
			key, _ := keys[0].(string)
			return key
		}
	}
	return ""
}

func rowInitial(e *expr, y string) (int64, bool) {
	top := int64(1)
	if key := rowBinder(e); key != "" {
		n, ok := rowScale(e.Operands[1], key, false)
		if !ok {
			return 0, false
		}
		e, top = e.Operands[0], n
	}
	if !rowCore(e, "range") {
		return 0, false
	}
	end := e.Operands[0]
	return top, end.Op == "add" && rowLen(end.Operands[0], y) && rowNumber(end.Operands[1], 1)
}

func (m *machine) compileRowScan(f *stmt) *rowScan {
	if !m.rowSignature(f, "Int", "List[Int]", "List[Int]") {
		return nil
	}
	x, y := f.Parameters[0].Name, f.Parameters[1].Name
	entry := rowUnguard(f.Expression, "Int")
	call := entry
	for call.Op == "conditional" {
		call = call.Operands[2]
	}
	r := m.rowCallee(f, call)
	if !m.rowSignature(r, "Int", "List[Int]", "List[Int]", "Int", "List[Int]") {
		return nil
	}
	a := call.Operands[1:]
	top, ok := rowInitial(a[3], y)
	if !ok || !rowName(a[0], x) || !rowName(a[1], y) || !rowNumber(a[2], 1) {
		return nil
	}

	rx, ry, i, prev := r.Parameters[0].Name, r.Parameters[1].Name, r.Parameters[2].Name, r.Parameters[3].Name
	body := rowUnguard(r.Expression, "Int")
	if !rowLoop(body, i, rx) {
		return nil
	}
	at := rowIndex(body.Operands[1], prev)
	next := body.Operands[2]
	if at == nil || !rowLen(at, ry) || !rowCallTo(next, r.Name, 4) {
		return nil
	}
	a = next.Operands[1:]
	if !rowName(a[0], rx) || !rowName(a[1], ry) || !rowStep(a[2], i, "add") {
		return nil
	}
	head, tail := rowCons(a[3])
	c := m.rowCallee(r, tail)
	if !m.rowSignature(c, "List[Int]", "List[Int]", "Int", "List[Int]", "Int", "Int") {
		return nil
	}
	a = tail.Operands[1:]
	ix := rowIndex(a[1], rx)
	if !rowName(a[0], prev) || ix == nil || !rowStep(ix, i, "sub") || !rowName(a[2], ry) || !rowNumber(a[3], 1) {
		return nil
	}
	side, ok := rowScale(head, i, false)
	seed, valid := rowScale(a[4], i, false)
	if !ok || !valid || seed != side {
		return nil
	}

	// A user-supplied early return on an empty dimension must agree with
	// the boundary implied by the loops. Never guess a default for it.
	for e := entry; e != call; e = e.Operands[2] {
		test := e.Operands[0]
		if test.Op != "cmp" || test.Value != "==" || !rowNumber(test.Operands[1], 0) {
			return nil
		}
		key, step := y, top
		if rowLen(test.Operands[0], y) {
			key, step = x, side
		} else if !rowLen(test.Operands[0], x) {
			return nil
		}
		n, ok := rowScale(e.Operands[1], key, true)
		if !ok || n != step {
			return nil
		}
	}
	same, different := compileCell(c, true), compileCell(c, false)
	if same.mask == 0 || different.mask == 0 {
		return nil
	}
	return &rowScan{f, r, c, top, side, same, different}
}

func (p *rowScan) current(m *machine) bool {
	return m.global.values[p.driver.Name] == p.driver && m.global.values[p.rows.Name] == p.rows && m.global.values[p.cells.Name] == p.cells
}
