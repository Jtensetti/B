package main

const smallScopeSize = 6

type localFrame struct {
	scope
	cells [smallScopeSize]localSlot
}

type localSlot struct {
	name  string
	value any
}

// Bee functions capture their module, never a caller's lexical frame.
// Reuse small frames within one machine, keeping global and wide scopes mapped.
func (m *machine) localScope(parent *scope, width int) *scope {
	if width > smallScopeSize {
		return parent.child()
	}
	if n := len(m.freeScopes); n > 0 {
		s := m.freeScopes[n-1]
		m.freeScopes[n-1] = nil
		m.freeScopes = m.freeScopes[:n-1]
		s.parent = parent
		return s
	}
	frame := &localFrame{}
	frame.parent, frame.slots = parent, frame.cells[:0]
	return &frame.scope
}

// Install slots in order. Only installed names participate in lookup.
func (s *scope) setSlot(i int, name string, value any) {
	if s.slots == nil {
		s.values[name] = value
		return
	}
	s.slots = s.slots[:i+1]
	s.slots[i] = localSlot{name, value}
}

func (m *machine) releaseScope(s *scope) {
	// A deep recursion must not retain an unbounded cache or its arguments.
	if s.slots != nil && len(m.freeScopes) < 256 {
		clear(s.slots)
		s.slots = s.slots[:0]
		s.parent = nil
		m.freeScopes = append(m.freeScopes, s)
	}
}
