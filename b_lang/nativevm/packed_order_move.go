package main

import "slices"

var sortOwnedWords func([]int64) bool

// Count occurrences conservatively, including potential reads from older
// function definitions and either side of a contract. Shadowing can only
// prevent this optimisation. Build the map once, on the first candidate.
type packedReads map[string]uint8

func (u packedReads) count(e *expr) {
	if e == nil {
		return
	}
	if e.Op == "name" {
		if name, ok := e.Value.(string); ok && u[name] < 2 {
			u[name]++
		}
	}
	for _, child := range e.Operands {
		u.count(child)
	}
}

// Called only for top-level, unmetered Preview execution. Linked modules
// have separate scopes and export functions, whose own bodies and contracts
// are included in the owning scope's read count. Ordinary reads
// materialize a boxed snapshot, and an already sorted input can be shared.
// Require a single read and a still-private unsorted array before moving it.
func (m *machine) takePackedOrder(stmts []stmt, index int, uses *packedReads) bool {
	if sortOwnedWords == nil || stmts[index].Op != "let" {
		return false
	}
	s := &stmts[index]
	e := s.Expression
	if e == nil || (e.Op != "core" && e.Op != "builtin") || e.Type != "List[Int]" || e.Value != "sorted" || len(e.Operands) != 1 {
		return false
	}
	arg := e.Operands[0]
	if arg == nil || arg.Op != "name" || arg.Type != "List[Int]" {
		return false
	}
	name, ok := arg.Value.(string)
	if !ok || name == "" || name == s.Name {
		return false
	}
	xs, ok := m.global.values[name].(*packedInts)
	if !ok || xs.boxed != nil || len(xs.data) < 1024 {
		return false
	}
	if *uses == nil {
		reads := packedReads{}
		for i := range stmts {
			t := &stmts[i]
			reads.count(t.Expression)
			reads.count(t.Requires)
			reads.count(t.Ensures)
		}
		*uses = reads
	}
	if (*uses)[name] != 1 || slices.IsSorted(xs.data) {
		return false
	}
	delete(m.global.values, name)
	if !sortOwnedWords(xs.data) {
		slices.Sort(xs.data)
	}
	m.global.values[s.Name] = xs
	return true
}
