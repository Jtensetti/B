package main

// Small named records can share their immutable ordered field names while
// every value gets its own cells. Unknown or repeated fields keep the old path.
type recordLayout struct{ keys []string }

func planRecordLayout(e *expr) *recordLayout {
	if e.Op != "record_make" {
		return nil
	}
	details, ok := e.Value.(map[string]any)
	if !ok {
		return nil
	}
	fields, ok := details["fields"].([]any)
	if !ok || len(fields) == 0 || len(fields) > 4 || len(fields) != len(e.Operands) {
		return nil
	}
	keys := make([]string, len(fields))
	for i, field := range fields {
		s, ok := field.(string)
		if !ok {
			return nil
		}
		for j := 0; j < i; j++ {
			if keys[j] == s {
				return nil
			}
		}
		keys[i] = s
	}
	return &recordLayout{keys}
}
