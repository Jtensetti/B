package main

// A slice stored directly in an interface needs a separate heap object for
// its three-word header. Typed readers may instead point at one of these
// descriptors. The cells remain ordinary Bee list storage and are always
// clipped so that an append cannot overwrite a neighboring value.
type storedList struct {
	items []any
}

const storedListBlockSize = 8

type storedListBlocks struct {
	remaining []storedList
}

func (b *storedListBlocks) next(items []any) *storedList {
	if len(b.remaining) == 0 {
		b.remaining = make([]storedList, storedListBlockSize)
	}
	value := &b.remaining[0]
	b.remaining = b.remaining[1:]
	value.items = items[:len(items):len(items)]
	return value
}

func listItems(value any) ([]any, bool) {
	switch value := value.(type) {
	case []any:
		return value, true
	case *storedList:
		if value != nil {
			return value.items, true
		}
	}
	return nil, false
}

// Keep the same programmer-error behavior as a direct []any assertion for
// non-list values. User-facing validation must continue to use listItems.
func mustList(value any) []any {
	if stored, ok := value.(*storedList); ok && stored != nil {
		return stored.items
	}
	return value.([]any)
}
