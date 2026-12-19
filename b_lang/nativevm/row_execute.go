package main

import (
	"math/big"

	"b-lang/bvm/internal/rowlanes"
)

// A path has at most 2^16 steps of magnitude < 2^30. Up to 2^16
// independent results can therefore be summed in a signed word. The
// packing budget also bounds retained input and temporary workspace.
const (
	maxRowAxis    = 1 << 15
	maxRowPairs   = 1 << 16
	maxRowSymbols = 1 << 18
)

func numericRow(v any) ([]int64, bool) {
	xs, ok := listItems(v)
	if !ok || len(xs) > maxRowAxis {
		return nil, false
	}
	row := make([]int64, len(xs))
	for i, x := range xs {
		n, ok := x.(*big.Int)
		if !ok || n == nil || !n.IsInt64() {
			return nil, false
		}
		row[i] = n.Int64()
	}
	return row, true
}

func (f *rowForm) evaluate(up, left, diag int64) int64 {
	if f.mask == 7 {
		a, b, c := up+f.cost[above], left+f.cost[beside], diag+f.cost[diagonal]
		if f.op == "max" {
			return max(a, b, c)
		}
		return min(a, b, c)
	}
	var best int64
	set := false
	for i, base := range [4]int64{up, left, diag, 0} {
		if f.mask&(1<<i) == 0 {
			continue
		}
		v := base + f.cost[i]
		if !set || (f.op == "min" && v < best) || (f.op == "max" && v > best) {
			best = v
		}
		set = true
	}
	return best
}

// Recycle only private storage. The upper cell becomes the next diagonal
// before its slot is overwritten. Space is linear in the row width.
func (p *rowScan) apply(x, y, work []int64) int64 {
	row := work[:len(y)+1]
	for j := range row {
		row[j] = int64(j) * p.top
	}
	for _, a := range x {
		diag := row[0]
		left := diag + p.side
		row[0] = left
		for j, b := range y {
			up := row[j+1]
			form := &p.different
			if a == b {
				form = &p.same
			}
			left = form.evaluate(up, left, diag)
			diag, row[j+1] = up, left
		}
	}
	return row[len(y)]
}

// Vectorize only when both branches have the same min/max reduction
// and edge increments. A separate path bound is checked per grid.
func (p *rowScan) narrow() (rowlanes.Rule, int64, bool) {
	a, b := p.same, p.different
	if a.mask != 7 || b.mask != 7 || a.op != b.op ||
		a.cost[above] != b.cost[above] || a.cost[beside] != b.cost[beside] {
		return rowlanes.Rule{}, 0, false
	}
	var high int64
	for _, v := range []int64{p.top, p.side, a.cost[above], a.cost[beside], a.cost[diagonal], b.cost[diagonal]} {
		if v < 0 || v > 255 {
			return rowlanes.Rule{}, 0, false
		}
		high = max(high, v)
	}
	return rowlanes.Rule{
		Up: byte(a.cost[above]), Left: byte(a.cost[beside]), Equal: byte(a.cost[diagonal]), Different: byte(b.cost[diagonal]),
		Top: byte(p.top), Side: byte(p.side), Max: a.op == "max",
	}, high, true
}

type rowPair struct{ x, y []int64 }
type rowGroup struct {
	x, y []rowlanes.Vector
	used int
}
type rowBatch struct {
	reducer *stmt
	plan    *rowScan
	input   []any
	rule    rowlanes.Rule
	groups  []rowGroup
	pairs   []rowPair
	vectors []rowlanes.Vector
	work    []int64
}

// No cell, partial sum or other result is cached. Input lists
// are immutable. Reuse a single packing only for the identical live slice
// and the same resolved declarations. apply fully initializes each row.
func (b *rowBatch) sum() int64 {
	var total int64
	for _, g := range b.groups {
		v := rowlanes.Apply(g.x, g.y, b.rule, b.vectors)
		for _, n := range v[:g.used] {
			total += int64(n)
		}
	}
	for _, p := range b.pairs {
		total += b.plan.apply(p.x, p.y, b.work)
	}
	return total
}

// An affine list projection may replace one index with the empty list.
// Negative Bee indices count from the end. Missing indices coalesce to [].
type rowProjection struct{ offset, empty int64 }

func (p rowProjection) get(rows [][]int64, i int) []int64 {
	if int64(i) == p.empty {
		return nil
	}
	k := int64(i) + p.offset
	if k < 0 {
		k += int64(len(rows))
	}
	if k < 0 || k >= int64(len(rows)) {
		return nil
	}
	return rows[k]
}

func compileRowProjection(e *expr, list, index string) (rowProjection, bool) {
	p := rowProjection{empty: -1}
	e = rowUnguard(e, "List[Int]")
	if e.Op == "conditional" {
		t := e.Operands[0]
		if t.Op != "cmp" || t.Value != "==" || !rowName(t.Operands[0], index) || !emptyRow(e.Operands[1]) {
			return p, false
		}
		n, ok := rowLiteral(t.Operands[1])
		if !ok {
			return p, false
		}
		p.empty = n
		e = e.Operands[2]
	}
	if e.Op != "coalesce" || !emptyRow(e.Operands[1]) {
		return p, false
	}
	k := rowIndex(e, list)
	if k == nil {
		return p, false
	}
	if k.Op == "add" || k.Op == "sub" {
		offset, ok := rowLiteral(k.Operands[1])
		if !ok {
			return p, false
		}
		if k.Op == "sub" {
			offset = -offset
		}
		p.offset = offset
		k = k.Operands[0]
	}
	return p, rowName(k, index)
}

func (m *machine) compileRowBatch(f *stmt, input []any) *rowBatch {
	if !m.rowSignature(f, "Int", "List[List[Int]]") || !rowCore(f.Expression, "sum") {
		return nil
	}
	list := f.Parameters[0].Name
	e := f.Expression.Operands[0]
	index := rowBinder(e)
	if index == "" || index == list {
		return nil
	}
	source, call := e.Operands[0], e.Operands[1]
	if !rowCore(source, "range") || !rowLen(source.Operands[0], list) {
		return nil
	}
	driver := m.rowCallee(f, call)
	if driver == nil || driver.Name == index || len(call.Operands) != 3 {
		return nil
	}
	x, ok := compileRowProjection(call.Operands[1], list, index)
	y, valid := compileRowProjection(call.Operands[2], list, index)
	if !ok || !valid {
		return nil
	}
	scan := m.compileRowScan(driver)
	if scan == nil {
		return nil
	}
	rows := make([][]int64, len(input))
	rule, high, vector := scan.narrow()
	symbols := 0
	for i, v := range input {
		r, ok := numericRow(v)
		symbols += len(r)
		if !ok || symbols > maxRowSymbols {
			return nil
		}
		rows[i] = r
		if !vector {
			continue
		}
		for _, n := range r {
			if uint64(n) > 255 {
				vector = false
				break
			}
		}
	}
	b := &rowBatch{plan: scan, reducer: f, input: input, rule: rule}
	partial := map[[2]int]int{}
	width, wide, packed := 0, 0, 0
	for i := range rows {
		a, d := x.get(rows, i), y.get(rows, i)
		m, n := len(a), len(d)
		key := [2]int{m, n}
		idx, exists := partial[key]
		if !vector || m+n > 255 || int64(m+n)*high > 255 || (!exists && packed+m+n > maxRowSymbols) {
			b.pairs = append(b.pairs, rowPair{a, d})
			wide = max(wide, n+1)
			continue
		}
		if !exists {
			idx = len(b.groups)
			partial[key] = idx
			b.groups = append(b.groups, rowGroup{x: make([]rowlanes.Vector, m), y: make([]rowlanes.Vector, n)})
			width = max(width, n+1)
			packed += m + n
		}
		g := &b.groups[idx]
		for j, v := range a {
			g.x[j][g.used] = byte(v)
		}
		for j, v := range d {
			g.y[j][g.used] = byte(v)
		}
		g.used++
		if g.used == rowlanes.Width {
			delete(partial, key)
		}
	}
	b.vectors = make([]rowlanes.Vector, width)
	b.work = make([]int64, wide)
	return b
}

// Return nil for any unproved shape or value. Planning has no effects,
// so fallback starts at the original call boundary, including its guards.
func (m *machine) rowCall(f *stmt, args []any) *big.Int {
	if len(args) == 1 && f.Parameters[0].Type == "List[List[Int]]" && rowCore(f.Expression, "sum") {
		input, ok := listItems(args[0])
		if !ok || len(input) == 0 || len(input) > maxRowPairs {
			return nil
		}
		b := m.batch
		if b == nil || b.reducer != f || len(input) != len(b.input) || &input[0] != &b.input[0] || !b.plan.current(m) {
			b = m.compileRowBatch(f, input)
			if b == nil {
				return nil
			}
			m.batch = b
		}
		return m.computedInteger(b.sum())
	}
	if len(args) == 2 && f.Parameters[0].Type == "List[Int]" && f.Parameters[1].Type == "List[Int]" {
		p := m.scan
		if p == nil || p.driver != f || !p.current(m) {
			p = m.compileRowScan(f)
			if p == nil {
				return nil
			}
			m.scan = p
		}
		x, ok := numericRow(args[0])
		if !ok {
			return nil
		}
		y, ok := numericRow(args[1])
		if !ok {
			return nil
		}
		return m.computedInteger(p.apply(x, y, make([]int64, len(y)+1)))
	}
	return nil
}
