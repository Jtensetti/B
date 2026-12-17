package main

// Assignable dynamic values still need to satisfy the declared field type
// before the record can be used, even if a different field is selected.
func checkedRecordField(v *expr, want string) *expr {
	expectType(want, v.Type)
	if numericWidening(v.Type, want) || narrowsDynamic(v.Type, want) {
		return &expr{Op: "guard", Type: want, Operands: []*expr{v}}
	}
	return v
}

func narrowsDynamic(actual, want string) bool {
	if actual == want || want == "Any" {
		return false
	}
	if actual == "Any" {
		return true
	}
	a, args := descriptor(actual)
	w, fields := descriptor(want)
	if w == "Option" && len(fields) == 1 && a != "Option" {
		return narrowsDynamic(actual, fields[0])
	}
	if a == w && len(args) > 0 && len(args) == len(fields) && (a == "Option" || a == "List" || a == "Dict") {
		return narrowsDynamic(args[len(args)-1], fields[len(fields)-1])
	}
	return false
}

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
		values[i] = checkedRecordField(values[i], f.Type)
	}
	return &expr{Op: "record_make", Type: name, Value: map[string]any{"record": name, "fields": keys}, Operands: values}
}

// Record updates inherit field types from the base, including contextual
// JSON types, but still evaluate supplied updates in source order.
func (c *checker) checkRecordUpdate(e *expr, env types) *expr {
	e.Operands[0] = c.check(e.Operands[0], env, "")
	typ := e.Operands[0].Type
	fields, ok := c.records[typ]
	if !ok {
		fail("E_TYPE: with update requires a record value, got %s", typ)
	}
	names := e.Value.([]string)
	typesByField := make(map[string]string, len(fields))
	for _, f := range fields {
		typesByField[f.Name] = f.Type
	}
	seen := map[string]bool{}
	for i, name := range names {
		want, ok := typesByField[name]
		if !ok {
			fail("E_NAME: Record %s has no field %s", typ, name)
		}
		if seen[name] {
			fail("E_NAME: Duplicate field %s in with update", name)
		}
		seen[name] = true
		v := c.check(e.Operands[i+1], env, want)
		e.Operands[i+1] = checkedRecordField(v, want)
	}
	e.Type = typ
	return e
}
