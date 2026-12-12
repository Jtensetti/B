package main

// Only read_bytes creates this private, immutable backing store. Reading
// stdin is eager. A general list consumer materializes at most one snapshot
// across aliases and releases the compact storage.
type storedOctets struct {
	raw   []byte
	boxed []any
}

func (xs *storedOctets) materialize() []any {
	if xs.boxed == nil {
		xs.boxed = inputOctets(xs.raw)
		xs.raw = nil
	}
	return xs.boxed
}

// A speculative lookup must respect shadowing and must not report a
// missing argument before expressions to its left have been evaluated.
func (m *machine) storedByteName(e *expr, s *scope) *storedOctets {
	if !m.preview || m.work != nil || e.Op != "name" || e.Type != "List[Int]" {
		return nil
	}
	name, ok := e.Value.(string)
	if !ok {
		return nil
	}
	value, _ := s.lookup(name)
	if xs, ok := value.(*storedOctets); ok && xs.boxed == nil {
		return xs
	}
	return nil
}
