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
	// A successful sorted(List[Int]) is already an exact List[Int].
	// Leave all conversions and other guards to the ordinary binding path.
	if e != nil && e.Op == "guard" && e.Type == "List[Int]" && len(e.Operands) == 1 {
		e = e.Operands[0]
	}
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
	if !ok || xs.boxed != nil || xs.size() < 1024 {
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
	if (*uses)[name] != 1 || xs.isOrdered() {
		return false
	}
	delete(m.global.values, name)
	xs.orderPrivate()
	m.global.values[s.Name] = xs
	return true
}

// In a descending run all equal Ints are indistinguishable. Keep narrow
// storage for that case, and avoid partitioning an already monotone input.
func descendingWords[T int32 | int64](words []T) bool {
	for i := 1; i < len(words); i++ {
		if words[i-1] < words[i] {
			return false
		}
	}
	return true
}

func (xs *packedInts) isOrdered() bool {
	if xs.small != nil {
		return slices.IsSorted(xs.small)
	}
	return slices.IsSorted(xs.data)
}

// Called only with an exclusively owned column and the native sorter.
// Widening a narrow column yields its own private vector buffer. Reuse
// that buffer throughout the sort, also on the fallback path.
func (xs *packedInts) orderPrivate() {
	if xs.small != nil {
		if descendingWords(xs.small) {
			slices.Reverse(xs.small)
			return
		}
		xs.widen()
	} else if descendingWords(xs.data) {
		slices.Reverse(xs.data)
		return
	}
	if !sortOwnedWords(xs.data) {
		slices.Sort(xs.data)
	}
}
