package main

// checkRecordConstructor matches the reference constructor's arity,
// contextual typing of named fields, and declaration-order evaluation.
func (c *checker) checkRecordConstructor(name string, fields []field, args []*expr, env types) *expr {
	named := false
	for _, arg := range args {
		named = named || arg.Op == "named_arg"
	}
	values := make([]*expr, len(fields))
	if !named {
		if len(args) != len(fields) {
			fail("E_ARITY: Record %s expects %d fields, got %d", name, len(fields), len(args))
		}
		for i, arg := range args {
			values[i] = c.check(arg, env, "")
		}
	} else {
		indices := make(map[string]int, len(fields))
		for i, f := range fields {
			indices[f.Name] = i
		}
		for _, arg := range args {
			var key string
			switch arg.Op {
			case "named_arg":
				key = arg.Value.(string)
				arg = arg.Operands[0]
			case "name":
				key = arg.Value.(string) // reference shorthand
			default:
				fail("E_TYPE: Named record construction for %s expects field: expr or shorthand field names", name)
			}
			i, ok := indices[key]
			if !ok {
				fail("E_NAME: Record %s has no field %s", name, key)
			}
			if values[i] != nil {
				fail("E_NAME: Duplicate field %s in %s", key, name)
			}
			values[i] = c.check(arg, env, fields[i].Type)
		}
	}
	keys := make([]string, len(fields))
	for i, f := range fields {
		if values[i] == nil {
			fail("E_ARITY: Record %s missing field %s", name, f.Name)
		}
	}
	for i, f := range fields {
		keys[i] = f.Name
		v := values[i]
		expectType(f.Type, v.Type)
		if numericWidening(v.Type, f.Type) {
			values[i] = &expr{Op: "guard", Type: f.Type, Operands: []*expr{v}}
		}
	}
	return &expr{Op: "record_make", Type: name, Value: map[string]any{"record": name, "fields": keys}, Operands: values}
}
