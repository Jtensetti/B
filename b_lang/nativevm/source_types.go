package main

import (
	"encoding/json"
	"fmt"
	"maps"
	"math/big"
	"slices"
	"strings"
)

type checker struct {
	// Homogeneous Preview summaries have ordinary dictionary types. Only
	// inferred aliases retain their labels for checked field access. These
	// facts are lexical and never become part of a serialized type.
	summaryFields map[*expr][]field
	summaryNames  map[string][]field
	constants     map[string]any
	globals       types
	locals        types
	parser        *sourceParser
	program       *program
	funcs         map[string]*stmt
	records       map[string][]field
	joinedShapes  map[string]bool
	enums         map[string]enumDecl
	dimensions    map[string]string
	effects       map[string]bool
	activePure    bool
	inLocalScope  bool
}
type types map[string]string

func (c *checker) checkPreviewBinder(operation, name string, env types) {
	if !sourceProfiles()[c.parser.edition]["scoped_numeric_proofs"] {
		return
	}
	if env[name] != "" || c.funcs[name] != nil || strings.HasPrefix(name, "_b_") ||
		slices.Contains([]string{"true", "false", "none", "if", "not"}, name) {
		fail("E_NAME: %s cannot bind %s: name is already in scope or reserved", operation, name)
	}
}

// Preview proofs must use binding identity, not just a matching global spelling.
// Child facts only replace constants known from the parent in this lexical scope.
func (c *checker) hidePreviewFacts(names ...string) checker {
	child := c.withLocalScope()
	if !sourceProfiles()[c.parser.edition]["scoped_numeric_proofs"] {
		return child
	}
	copied, copiedNames := false, false
	for _, name := range names {
		if _, exists := child.summaryNames[name]; exists {
			if !copiedNames {
				child.summaryNames = maps.Clone(c.summaryNames)
				copiedNames = true
			}
			delete(child.summaryNames, name)
		}
		if _, exists := child.constants[name]; exists {
			if !copied {
				child.constants = maps.Clone(c.constants)
				copied = true
			}
			delete(child.constants, name)
		}
	}
	return child
}

// Use a conservative native fact boundary for scopes that can introduce
// new bindings, even in editions that allow a binding to shadow a global.
func (c *checker) withLocalScope() checker {
	child := *c
	child.inLocalScope = true
	return child
}

func restoreSourceType(local, parent types, name string) {
	if t, exists := parent[name]; exists {
		local[name] = t
	} else {
		delete(local, name)
	}
}

func (env types) local() types {
	n := types{}
	for k, v := range env {
		n[k] = v
	}
	return n
}
func isNumericType(t string) bool {
	return t == "Int" || t == "Float" || strings.HasPrefix(t, "Int[") || strings.HasPrefix(t, "Float[")
}

// Relational operators can order scalars and lists of orderable values.
func supportsSourceOrdering(t string) bool {
	for strings.HasPrefix(t, "List[") {
		t = itemType(t)
	}
	return isNumericType(t) || t == "Bool" || t == "Text" || t == "Any"
}
func option(t string) string {
	if t == "None" || strings.HasPrefix(t, "Option[") {
		return t
	}
	return "Option[" + t + "]"
}
func itemType(t string) string {
	_, args := descriptor(t)
	if len(args) == 0 {
		return "Any"
	}
	return args[len(args)-1]
}
func unify(a, b string) string {
	return unifySource(a, b, false)
}

func unifySource(a, b string, previewLiteral bool) string {
	if a == b {
		return a
	}
	if a == "Any" {
		return b
	}
	if b == "Any" {
		return a
	}
	if a == "None" {
		return option(b)
	}
	if b == "None" {
		return option(a)
	}
	// Preview collection literals can widen a numeric value next to an
	// optional numeric value while keeping the possibility of None.
	if previewLiteral && (strings.HasPrefix(a, "Option[") || strings.HasPrefix(b, "Option[")) {
		innerA, innerB := unwrappedSourceOption(a), unwrappedSourceOption(b)
		if (innerA == "Int" && innerB == "Float") || (innerA == "Float" && innerB == "Int") {
			return "Option[Float]"
		}
	}
	if strings.HasPrefix(a, "Option[") {
		if b == itemType(a) {
			return a
		}
	}
	if strings.HasPrefix(b, "Option[") {
		if a == itemType(b) {
			return b
		}
	}
	if (a == "Int" && b == "Float") || (b == "Int" && a == "Float") {
		return "Float"
	}
	x, xs := descriptor(a)
	y, ys := descriptor(b)
	if x == y && len(xs) > 0 && len(xs) == len(ys) && slices.Contains([]string{"List", "Dict", "Option"}, x) {
		var ts []string
		for i := range xs {
			ts = append(ts, unifySource(xs[i], ys[i], previewLiteral))
		}
		return x + "[" + strings.Join(ts, ", ") + "]"
	}
	fail("E_TYPE: incompatible %s and %s", a, b)
	return ""
}

// A dynamic branch does not acquire its sibling's concrete type. Keep
// that property at Preview's branch joins, without changing historical
// editions or typed joins for non-branch source expressions.
func (c *checker) joinPreviewBranches(a, b string) string {
	common := previewBranchTypeWith(a, b, c.previewSortedShapeJoin)
	if common == "Any" && a != "Any" && b != "Any" {
		fail("E_TYPE: incompatible %s and %s", a, b)
	}
	return common
}

// A shared container still has a useful shape when its branches disagree
// about a nested value. Only a shape-less, wholly incompatible join fails.
func previewBranchTypeWith(a, b string, shapes func(string, string) string) string {
	if a == b {
		return a
	}
	if a == "Any" || b == "Any" {
		return "Any"
	}
	if a == "None" || b == "None" {
		return unify(a, b)
	}
	x, xs := descriptor(a)
	y, ys := descriptor(b)
	leftOptional, rightOptional := x == "Option" && len(xs) == 1, y == "Option" && len(ys) == 1
	if leftOptional || rightOptional {
		if leftOptional {
			a = xs[0]
		}
		if rightOptional {
			b = ys[0]
		}
		inner := previewBranchTypeWith(a, b, shapes)
		if inner == "Any" {
			return "Any"
		}
		return option(inner)
	}
	if x == "List" && y == "List" && len(xs) == 1 && len(ys) == 1 {
		return "List[" + previewBranchTypeWith(xs[0], ys[0], shapes) + "]"
	}
	if x == "Dict" && y == "Dict" && len(xs) == 2 && len(ys) == 2 && xs[0] == ys[0] {
		return "Dict[" + xs[0] + ", " + previewBranchTypeWith(xs[1], ys[1], shapes) + "]"
	}
	if (a == "Int" && b == "Float") || (a == "Float" && b == "Int") {
		return "Float"
	}
	if shapes != nil && anonymousShape(a) && anonymousShape(b) {
		return shapes(a, b)
	}
	return "Any"
}

func anonymousShape(t string) bool { return strings.HasPrefix(t, "$record") }

// A runtime key can select either nested record. Order is not part of the
// type, but a field from only one branch is not safe to treat as shared.
func (c *checker) previewShapeJoin(a, b string) string {
	return c.joinRecordShapes(a, b, false, c.previewShapeJoin)
}

func (c *checker) previewSortedShapeJoin(a, b string) string {
	return c.joinRecordShapes(a, b, true, c.previewSortedShapeJoin)
}

func (c *checker) joinRecordShapes(a, b string, sorted bool, join func(string, string) string) string {
	left, right := c.records[a], c.records[b]
	if len(left) != len(right) {
		return "Any"
	}
	byName := make(map[string]string, len(right))
	for _, f := range right {
		byName[f.Name] = f.Type
	}
	fields := make([]field, 0, len(left))
	for _, f := range left {
		other, found := byName[f.Name]
		if !found {
			return "Any"
		}
		merged := previewBranchTypeWith(f.Type, other, join)
		if merged == "Any" && f.Type != "Any" && other != "Any" {
			return "Any"
		}
		fields = append(fields, field{Name: f.Name, Type: merged})
	}
	if sorted {
		slices.SortFunc(fields, func(a, b field) int { return strings.Compare(a.Name, b.Name) })
	}
	count := len(c.program.Records)
	name := c.shape(fields)
	if len(c.program.Records) != count {
		c.joinedShapes[name] = true
	}
	return name
}

func assignable(want, got string) bool {
	if want == got || want == "Any" || got == "Any" || want == "Float" && got == "Int" {
		return true
	}
	w, wa := descriptor(want)
	g, ga := descriptor(got)
	if w == "Option" && len(wa) == 1 && g != "Option" {
		return got == "None" || assignable(wa[0], got)
	}
	if w != g || len(wa) != len(ga) || len(wa) == 0 {
		return false
	}
	for i := range wa {
		if !assignable(wa[i], ga[i]) {
			return false
		}
	}
	return true
}
func expectType(want, got string) {
	if !assignable(want, got) {
		fail("E_TYPE: expected %s, found %s", want, got)
	}
}
func (c *checker) resolve(t string) string {
	if t == "Color" && c.parser.edition == "0.39-preview" {
		return t
	}
	if dot := strings.IndexByte(t, '.'); dot > 0 && !strings.Contains(t, "[") {
		alias, rest := t[:dot], t[dot+1:]
		if prefix, ok := c.parser.imports[alias]; ok {
			t = prefix + rest
		}
	}
	if x, ok := c.dimensions[t]; ok && sourceProfiles()[c.parser.edition]["quantity"] {
		return x
	}
	base, args := descriptor(t)
	if _, ok := c.records[t]; ok {
		return t
	}
	if _, ok := c.enums[t]; ok {
		return t
	}
	if dimension, ok := c.dimensions[base]; ok && len(args) == 1 && sourceProfiles()[c.parser.edition]["quantity"] {
		if u, ok := c.parser.units[args[0]]; !ok || dimName(u.dim) != dimension {
			fail("E_UNIT: %s is not a unit of %s", args[0], base)
		}
		return dimension
	}
	switch base {
	case "Rate", "Kurs":
		if len(args) == 2 && sourceProfiles()[c.parser.edition]["quantity"] && c.parser.currencies[args[0]] && c.parser.currencies[args[1]] {
			return dimName(dimensions(dimension{args[0]: 1}, dimension{args[1]: 1}, -1))
		}
	case "Money", "Pengar":
		if len(args) == 1 {
			if u, ok := c.parser.units[args[0]]; ok && sourceProfiles()[c.parser.edition]["quantity"] && c.parser.currencies[args[0]] {
				return dimName(u.dim)
			}
		}
	case "Int", "Float", "Text", "Bool", "Any", "None":
		if (base == "Int" || base == "Float") && len(args) == 1 && c.parser.tagged[args[0]] {
			return base + "[" + args[0] + "]"
		}
		if len(args) == 0 {
			return base
		}
	case "Option", "List":
		if len(args) == 1 {
			item := c.resolve(args[0])
			if strings.Contains(item, "^") {
				fail("E_UNIT: quantities inside %s need a scalar representation", base)
			}
			return base + "[" + item + "]"
		}
	case "Dict":
		if len(args) == 2 && args[0] == "Text" {
			item := c.resolve(args[1])
			if c.parser.edition == "0.39-preview" && strings.Contains(item, "^") {
				fail("E_UNIT: quantities inside Dict need a scalar representation")
			}
			return "Dict[Text, " + item + "]"
		}
	}
	if c.parser.tagged[t] && sourceProfiles()[c.parser.edition]["bare_unit_tag"] {
		return "Float[" + t + "]"
	}
	if _, ok := c.parser.units[t]; ok {
		return dimName(c.parser.units[t].dim)
	}
	fail("E_TYPE: unknown type %s", t)
	return ""
}

// Preview verifies an untyped index before the VM accesses the collection.
// Frozen editions continue to emit the original instructions.
func (c *checker) subscriptKey(e *expr, want string) *expr {
	if c.parser.edition == "0.39-preview" {
		return guardAs(e, want)
	}
	expectType(want, e.Type)
	return e
}

func guardAs(e *expr, t string) *expr {
	return guardArgument(e, t, nil, 0)
}
func guardArgument(e *expr, t string, site *callSite, argument int) *expr {
	if zeroQuantity(e, t) {
		out := floatNode(rat("0"))
		out.Type = t
		return out
	}
	if !assignable(t, e.Type) {
		if site != nil {
			fail("E_TYPE: expected %s, found %s (argument %d to %s at %s:%d:%d)",
				t, e.Type, argument, site.callee, site.file, site.line, site.column)
		}
		fail("E_TYPE: expected %s, found %s", t, e.Type)
	}
	if t == e.Type {
		return e
	}
	return &expr{Op: "guard", Type: t, Operands: []*expr{e}}
}

// An explicit binding must carry its declared dimension even when its
// value is zero. Function returns and arguments keep their zero exception.
func (c *checker) annotatedBinding(e *expr, t string) *expr {
	if c.parser.edition == "0.39-preview" && e.Type != t &&
		(strings.Contains(e.Type, "^") || strings.Contains(t, "^")) {
		fail("E_UNIT: binding expects %s, found %s", t, e.Type)
	}
	return c.annotatedValue(e, t)
}

// A Preview expression can infer Float from a structural join without
// converting the selected value. At an explicit annotation, match the
// reference compiler's conversion without changing unannotated uses.
func (c *checker) annotatedValue(e *expr, t string) *expr {
	// A contextual JSON decoder already applies the same type to its
	// own values. Do not copy a checked Float collection a second time.
	if c.parser.edition == "0.39-preview" && e.Type == t &&
		e.Op != "guard" && e.Op != "builtin_from_json" && e.Op != "builtin_from_json_preview" && c.carriesPlainFloat(t) {
		return &expr{Op: "guard", Type: t, Operands: []*expr{e}}
	}
	return guardAs(e, t)
}

// A type can contain a selected Int even when the outer declaration is
// nominal. Walk the resolved fields, visiting recursive variants only once
// per annotation. A decoder or a previous guard already did this conversion.
func (c *checker) carriesPlainFloat(t string) bool {
	seen := make(map[string]bool)
	var visit func(string) bool
	fieldsCarry := func(fields []field) bool {
		for _, f := range fields {
			if visit(f.Type) {
				return true
			}
		}
		return false
	}
	visit = func(t string) bool {
		base, args := descriptor(t)
		switch base {
		case "Float":
			return len(args) == 0
		case "Option", "List", "Dict":
			return len(args) != 0 && visit(args[len(args)-1])
		}
		if seen[base] {
			return false
		}
		seen[base] = true
		if fieldsCarry(c.records[base]) {
			return true
		}
		for _, variant := range c.enums[base].Variants {
			if fieldsCarry(variant.Fields) {
				return true
			}
		}
		return false
	}
	return visit(t)
}

// Numeric joins changed across releases. Preserve the value representation
// the selected compiler produced, including within nested collections.
func numericWidening(actual, want string) bool {
	if actual == want {
		return false
	}
	a, as := descriptor(actual)
	w, ws := descriptor(want)
	if w == "Option" && len(ws) == 1 {
		if a == "Option" {
			actual = as[0]
		}
		return numericWidening(actual, ws[0])
	}
	if a == w && (a == "List" || a == "Dict") {
		return numericWidening(as[len(as)-1], ws[len(ws)-1])
	}
	return a == "Int" && w == "Float" && slices.Equal(as, ws)
}

// Only chosen Preview branches adopt the common anonymous record shape.
// Runtime key selection has separate rules and must keep raw field values.
func (c *checker) widenBranch(e *expr, want, join string) *expr {
	if c.parser.edition == "0.39-preview" && c.structuralBranchGuard(e.Type, want) {
		return &expr{Op: "guard", Type: want, Operands: []*expr{e}}
	}
	return c.widen(e, want, join)
}

func (c *checker) structuralBranchGuard(actual, want string) bool {
	if actual == want {
		return false
	}
	a, as := descriptor(actual)
	w, ws := descriptor(want)
	if w == "Option" && len(ws) == 1 {
		if a == "Option" && len(as) == 1 {
			actual = as[0]
		}
		return c.structuralBranchGuard(actual, ws[0])
	}
	if a == w && (a == "List" || a == "Dict") && len(as) > 0 && len(ws) > 0 {
		return c.structuralBranchGuard(as[len(as)-1], ws[len(ws)-1])
	}
	if !anonymousShape(actual) || !anonymousShape(want) {
		return false
	}
	have, need := c.records[actual], c.records[want]
	for i, f := range need {
		if i >= len(have) || f.Name != have[i].Name ||
			numericWidening(have[i].Type, f.Type) || c.structuralBranchGuard(have[i].Type, f.Type) {
			return true
		}
	}
	return false
}

func (c *checker) widen(e *expr, want, join string) *expr {
	if sourceProfiles()[c.parser.edition]["widen_"+join] && numericWidening(e.Type, want) {
		return &expr{Op: "guard", Type: want, Operands: []*expr{e}}
	}
	return e
}

// Keep dynamic values checked at the point a Boolean expression is evaluated.
func (c *checker) booleanOperand(e *expr) *expr {
	if sourceProfiles()[c.parser.edition]["guard_dynamic_boolean"] {
		return guardAs(e, "Bool")
	}
	expectType("Bool", e.Type)
	return e
}

func (c *checker) effect(name string) {
	if c.activePure {
		fail("E_EFFECT: %s in a pure function", name)
	}
	if p := c.parser.permits; p != nil && !p[name] {
		fail("E_EFFECT: %s is not permitted", name)
	}
}
func (c *checker) word(name string, kids []*expr) string {
	a, ok := wordArity[name]
	if !ok || colorWord(name) && c.parser.edition != "0.39-preview" {
		fail("E_NAME: unknown function %s", name)
	}
	if len(kids) < a.min || len(kids) > a.max {
		fail("E_ARITY: %s expects %d..%d arguments", name, a.min, a.max)
	}
	if len(kids) == 0 {
		c.effect("console")
		return "Text"
	}
	arg := kids[0].Type
	if name == "round" && sourceProfiles()[c.parser.edition]["round_preserve_int"] {
		if (arg != "Int" && arg != "Float") || (len(kids) == 2 && kids[1].Type != "Int") {
			fail("E_TYPE: round_number needs a number and an optional Int of decimals")
		}
	}
	switch name {
	case "abs", "round", "ceil", "floor", "round_even", "round_away", "to_float", "to_int", "scalar":
		if (name == "to_int" || name == "to_float") && arg == "Text" {
			if name == "to_int" {
				return "Int"
			}
			return "Float"
		}
		if !isNumericType(arg) && arg != "Any" {
			fail("E_TYPE: %s needs a number", name)
		}
		if len(kids) == 2 {
			expectType("Int", kids[1].Type)
		}
		switch name {
		case "round":
			if len(kids) == 2 {
				return arg
			}
			return "Int"
		case "ceil", "floor", "round_even", "round_away", "to_int":
			return "Int"
		case "to_float":
			return "Float"
		case "scalar":
			if strings.HasPrefix(arg, "Int[") {
				return "Int"
			}
			if strings.HasPrefix(arg, "Float[") {
				return "Float"
			}
		}
		return arg
	case "to_fixed":
		// An untyped amount must cross a numeric guard before formatting.
		if arg == "Any" && c.parser.edition == "0.39-preview" {
			fail("E_TYPE: argument 1 to to_fixed: expected numeric value, got Any")
		}
		if !isNumericType(arg) && arg != "Any" {
			fail("E_TYPE: to_fixed needs a number")
		}
		expectType("Int", kids[1].Type)
		if sourceProfiles()[c.parser.edition]["scoped_numeric_proofs"] {
			if value, known := constantValue(kids[1], c.constants, c.proofMachine()); known {
				if precision, ok := value.(*big.Int); ok {
					if precision.Sign() < 0 {
						fail("E_TYPE: show_decimals decimals must be >= 0")
					}
					if c.parser.edition == "0.39-preview" && (!precision.IsInt64() || precision.Int64() > maxPreviewFixedPlaces) {
						fail("E_TYPE: show_decimals decimals must be <= %d", maxPreviewFixedPlaces)
					}
				}
			}
		}
		return "Text"
	case "hex", "rgb", "contrast_ratio":
		return c.colorType(name, kids)
	case "money_add", "money_sub", "money_mul":
		for _, k := range kids {
			if strings.Contains(k.Type, "^") {
				fail("E_UNIT: convert a quantity before calling %s", name)
			}
			if !isNumericType(k.Type) {
				fail("E_TYPE: %s expects numeric arguments", name)
			}
		}
		return "Float"
	case "clamp":
		if !isNumericType(arg) || !isNumericType(kids[1].Type) || !isNumericType(kids[2].Type) {
			fail("E_TYPE: clamp expects numeric arguments")
		}
		return unify(unify(arg, kids[1].Type), kids[2].Type)
	case "len":
		if arg != "Text" && !strings.HasPrefix(arg, "List[") && !strings.HasPrefix(arg, "Dict[") {
			fail("E_TYPE: len expects a collection")
		}
		return "Int"
	case "text":
		if !slices.Contains([]string{"Int", "Float", "Text", "Bool", "Any"}, arg) {
			fail("E_TYPE: text requires a scalar")
		}
		return "Text"
	case "to_json":
		if sourceProfiles()[c.parser.edition]["json_typed_output"] &&
			(arg == "Any" || arg == "Function" || arg == "Module") {
			fail("E_TYPE: to_json needs a typed value, got %s", arg)
		}
		return "Text"
	case "to_text", "json_encode":
		return "Text"
	case "upper", "lower", "trim", "str_lower", "str_upper", "str_trim":
		expectType("Text", arg)
		return "Text"
	case "str_replace", "replace", "str_contains", "contains", "str_starts", "starts_with", "str_ends", "ends_with", "str_split", "split":
		for _, k := range kids {
			expectType("Text", k.Type)
		}
		switch name {
		case "str_replace", "replace":
			return "Text"
		case "str_split", "split":
			return "List[Text]"
		}
		return "Bool"
	case "range":
		expectType("Int", arg)
		return "List[Int]"
	case "div_euclid", "rem_euclid", "rem_trunc":
		for _, k := range kids {
			expectType("Int", k.Type)
		}
		if sourceProfiles()[c.parser.edition]["euclidean_zero_check"] {
			facts := map[string]any(nil)
			if sourceProfiles()[c.parser.edition]["scoped_numeric_proofs"] {
				facts = c.constants
			}
			if v, known := constantValue(kids[1], facts, c.proofMachine()); known && equal(v, integer(0)) {
				fail("E_DIV_ZERO: guaranteed division by zero")
			}
		}
		return "Int"
	case "min", "max":
		other := kids[1].Type
		if sourceProfiles()[c.parser.edition]["order_pair_checks"] {
			if arg == "Any" || other == "Any" {
				fail("E_TYPE: %s of two values requires known ordered types", name)
			}
			result := unify(arg, other)
			leaf := result
			for strings.HasPrefix(leaf, "List[") {
				leaf = itemType(leaf)
			}
			if !isNumericType(leaf) && !slices.Contains([]string{"Bool", "Text", "Any"}, leaf) {
				fail("E_TYPE: %s cannot order values of type %s", name, result)
			}
			return result
		}
		return unify(arg, other)
	case "sorted", "sum", "min_of", "max_of":
		if !strings.HasPrefix(arg, "List[") {
			fail("E_TYPE: %s expects a list", name)
		}
		t := itemType(arg)
		if name == "sorted" || name == "min_of" || name == "max_of" {
			leaf := t
			for strings.HasPrefix(leaf, "List[") {
				leaf = itemType(leaf)
			}
			boolLists := leaf == "Bool" && sourceProfiles()[c.parser.edition]["order_bool_lists"]
			if !boolLists && !slices.Contains([]string{"Int", "Float", "Text", "Any"}, leaf) {
				fail("E_TYPE: cannot sort %s", arg)
			}
			if name == "sorted" {
				return arg
			}
			return option(t)
		}
		if name == "sum" {
			if !isNumericType(t) {
				fail("E_TYPE: sum expects numbers")
			}
			return t
		}
		return option(t)
	case "keys", "values":
		if !strings.HasPrefix(arg, "Dict[") {
			fail("E_TYPE: %s expects a dictionary", name)
		}
		if name == "keys" {
			return "List[Text]"
		}
		return "List[" + itemType(arg) + "]"
	case "join", "str_join":
		expectType("List[Text]", arg)
		expectType("Text", kids[1].Type)
		return "Text"
	}
	fail("E_TYPE: unsupported core word %s", name)
	return ""
}
func (c *checker) shape(fields []field) string {
	for _, r := range c.program.Records {
		if slices.Equal(r.Fields, fields) {
			return r.Name
		}
	}
	name := fmt.Sprintf("$record%d", len(c.program.Records))
	c.program.Records = append(c.program.Records, record{Name: name, Fields: fields})
	c.records[name] = fields
	return name
}

// Module-qualified types are resolved separately. Only value expressions
// can see a let or match binding that hides an import in the current scope.
func (c *checker) valueImport(alias string, env types, op string) (string, bool) {
	prefix, found := c.parser.imports[alias]
	if found && c.parser.edition == "0.39-preview" && env[alias] != "" {
		// Qualified calls must not fall through to a linked library.
		if op == "invoke" {
			fail("E_TYPE: cannot call module member on %s", env[alias])
		}
		return "", false
	}
	return prefix, found
}

func (c *checker) check(e *expr, env types, hint string) *expr {
	if e == nil {
		return nil
	}
	op := e.Op
	k := e.Operands
	switch op {
	case "literal":
		switch v := e.Value.(type) {
		case nil:
			e.Type = "None"
		case bool:
			e.Type = "Bool"
		case string:
			e.Type = "Text"
		case json.Number:
			e.Type = "Int"
			if strings.ContainsAny(string(v), ".eE") {
				e.Type = "Float"
			}
		}
		return e
	case "name":
		n := e.Value.(string)
		if g, found := c.parser.groups[n]; found {
			var vs []*expr
			for _, v := range g.values {
				vs = append(vs, literal(v))
			}
			return c.check(expression("list", nil, vs...), env, hint)
		}
		if c.activePure && c.globals[n] != "" && c.locals[n] == "" {
			if _, known := c.constants[n]; !known || strings.HasPrefix(c.globals[n], "List[") || strings.HasPrefix(c.globals[n], "Dict[") {
				fail("E_EFFECT: pure function captures global %s", n)
			}
		}
		var ok bool
		e.Type, ok = env[n]
		if !ok {
			fail("E_NAME: undefined %s", n)
		}
		if fields := c.summaryNames[n]; fields != nil {
			c.summaryFields[e] = fields
		}
		return e
	case "neg":
		if k[0].Op == "quantity" && k[0].Operands[0].Op == "literal" {
			magnitude := k[0].Operands[0]
			magnitude.Value = json.Number("-" + magnitude.Value.(json.Number).String())
			return c.check(k[0], env, hint)
		}
	case "attribute":
		// Handle module alias access (m.val) and 0-arg enum variant access (Enum.Variant or m.Enum.Variant)
		if k[0].Op == "name" {
			head := k[0].Value.(string)
			member := e.Value.(string)
			if prefix, isMod := c.valueImport(head, env, op); isMod {
				return c.check(&expr{Op: "name", Value: prefix + member}, env, hint)
			}
			if ed, isEnum := c.enums[head]; isEnum {
				for _, v := range ed.Variants {
					if v.Name == member {
						if len(v.Fields) != 0 {
							fail("E_ARITY: %s.%s expects %d argument(s)", head, member, len(v.Fields))
						}
						return &expr{Op: "enum_make", Type: head, Value: map[string]any{"enum": head, "variant": member}}
					}
				}
				fail("E_NAME: enum %s has no variant %s", head, member)
			}
		} else if k[0].Op == "attribute" && k[0].Operands[0].Op == "name" {
			alias := k[0].Operands[0].Value.(string)
			if prefix, isMod := c.valueImport(alias, env, op); isMod {
				ename := prefix + k[0].Value.(string)
				member := e.Value.(string)
				if ed, isEnum := c.enums[ename]; isEnum {
					for _, v := range ed.Variants {
						if v.Name == member {
							if len(v.Fields) != 0 {
								fail("E_ARITY: %s.%s expects %d argument(s)", ename, member, len(v.Fields))
							}
							return &expr{Op: "enum_make", Type: ename, Value: map[string]any{"enum": ename, "variant": member}}
						}
					}
					fail("E_NAME: enum %s has no variant %s", ename, member)
				}
			}
		}
	case "match_raw":
		scrut := c.check(k[0], env, "")
		ed, ok := c.enums[scrut.Type]
		if !ok {
			fail("E_MATCH: match requires an enum value, got %s", scrut.Type)
		}
		vmap := map[string]enumVariant{}
		for _, v := range ed.Variants {
			vmap[v.Name] = v
		}
		rawArms := e.Value.([][]any)
		seen := map[string]bool{}
		armMeta := make([]any, 0, len(rawArms))
		armNodes := make([]*expr, 0, len(rawArms))
		hasWildcard := false
		for i, arm := range rawArms {
			pat := arm[0].(string)
			binders := arm[1].([]any)
			if pat == "_" {
				if len(binders) != 0 || i != len(rawArms)-1 {
					fail("E_MATCH: wildcard must be the last arm and cannot bind variables")
				}
				hasWildcard = true
				armMeta = append(armMeta, []any{nil, binders})
				armNodes = append(armNodes, c.check(k[i+1], env, hint))
				break
			}
			parts := strings.Split(pat, ".")
			var ename, vname string
			if len(parts) == 2 {
				ename, vname = parts[0], parts[1]
			} else if len(parts) == 3 {
				if prefix, isMod := c.parser.imports[parts[0]]; isMod {
					ename, vname = prefix+parts[1], parts[2]
				} else {
					fail("E_MATCH: unknown enum module %s", parts[0])
				}
			} else {
				fail("E_MATCH: expected Enum.Variant pattern, got %s", pat)
			}
			if ename != ed.Name {
				fail("E_MATCH: pattern %s does not match enum %s", pat, ed.Name)
			}
			vdef, exists := vmap[vname]
			if !exists {
				fail("E_MATCH: enum %s has no variant %s", ed.Name, vname)
			}
			if seen[vname] {
				fail("E_MATCH_DUPLICATE: duplicate match arm for %s.%s", ed.Name, vname)
			}
			seen[vname] = true
			if len(binders) != len(vdef.Fields) {
				fail("E_MATCH_ARITY: %s.%s has %d field(s), got %d binder(s)", ed.Name, vname, len(vdef.Fields), len(binders))
			}
			local := env.local()
			names := make([]string, 0, len(binders))
			binderChecks := sourceProfiles()[c.parser.edition]["match_binder_checks"]
			seenBinders := map[string]bool{}
			encodedBinders := binders
			for i, b := range binders {
				name := b.(string)
				if binderChecks {
					if seenBinders[name] {
						fail("E_NAME: duplicate binder in match arm %s", pat)
					}
					if strings.HasPrefix(name, "_b_") || slices.Contains([]string{"true", "false", "none", "if", "not"}, name) {
						fail("E_NAME: reserved match binder %s", name)
					}
					seenBinders[name] = true
					if name == "_" {
						// Keep the positional slot but never bind a source name.
						// Existing runtime readers also accept this private name.
						encodedBinders = slices.Clone(binders)
						encodedBinders[i] = "@discard"
						continue
					}
				}
				names = append(names, name)
			}
			armChecker := c.hidePreviewFacts(names...)
			armChecker.locals = c.locals.local()
			for j, b := range binders {
				name := b.(string)
				if binderChecks && name == "_" {
					continue
				}
				local[name] = vdef.Fields[j].Type
				armChecker.locals[name] = vdef.Fields[j].Type
			}
			armMeta = append(armMeta, []any{vname, encodedBinders})
			armNodes = append(armNodes, armChecker.check(k[i+1], local, hint))
		}
		var missing []string
		for _, v := range ed.Variants {
			if !seen[v.Name] {
				missing = append(missing, ed.Name+"."+v.Name)
			}
		}
		if !hasWildcard && len(missing) > 0 {
			fail("E_EXHAUSTIVE: non-exhaustive match on %s; missing: %s", ed.Name, strings.Join(missing, ", "))
		}
		if len(armNodes) == 0 {
			fail("E_MATCH: expected a match arm")
		}
		resType := armNodes[0].Type
		previewJoin := sourceProfiles()[c.parser.edition]["match_dynamic_parity"]
		for _, n := range armNodes[1:] {
			if previewJoin {
				resType = c.joinPreviewBranches(resType, n.Type)
			} else {
				resType = unify(resType, n.Type)
			}
		}
		ops := make([]*expr, 0, len(armNodes)+1)
		ops = append(ops, scrut)
		for _, n := range armNodes {
			ops = append(ops, c.widenBranch(n, resType, "match"))
		}
		return &expr{Op: "match", Type: resType, Value: map[string]any{"enum": ed.Name, "arms": armMeta}, Operands: ops}
	case "invoke":
		target := k[0]
		// Check Enum.Variant(args...) or m.Enum.Variant(args...)
		if target.Op == "attribute" {
			var ename string
			vname := target.Value.(string)
			if target.Operands[0].Op == "name" {
				cand := target.Operands[0].Value.(string)
				if _, ok := c.enums[cand]; ok {
					ename = cand
				}
			} else if target.Operands[0].Op == "attribute" && target.Operands[0].Operands[0].Op == "name" {
				alias := target.Operands[0].Operands[0].Value.(string)
				if prefix, isMod := c.valueImport(alias, env, op); isMod {
					cand := prefix + target.Operands[0].Value.(string)
					if _, ok := c.enums[cand]; ok {
						ename = cand
					}
				}
			}
			if ename != "" {
				ed := c.enums[ename]
				for _, v := range ed.Variants {
					if v.Name == vname {
						if len(k)-1 != len(v.Fields) {
							fail("E_ARITY: %s.%s expects %d argument(s), got %d", ename, vname, len(v.Fields), len(k)-1)
						}
						ops := make([]*expr, 0, len(v.Fields))
						for i, argExpr := range k[1:] {
							checked := c.check(argExpr, env, v.Fields[i].Type)
							ops = append(ops, guardAs(checked, v.Fields[i].Type))
						}
						return &expr{Op: "enum_make", Type: ename, Value: map[string]any{"enum": ename, "variant": vname}, Operands: ops}
					}
				}
				fail("E_NAME: enum %s has no variant %s", ename, vname)
			}
		}
		name, _ := target.Value.(string)
		if target.Op == "attribute" && target.Operands[0].Op == "name" {
			head := target.Operands[0].Value.(string)
			if prefix, isMod := c.valueImport(head, env, op); isMod {
				name = prefix + name
			} else {
				name = qualifiedName(head, name)
			}
		} else if target.Op != "name" {
			fail("E_NAME: expected a named function")
		}
		if fs, ok := c.records[name]; ok {
			if sourceProfiles()[c.parser.edition]["record_constructor_parity"] {
				return c.checkRecordConstructor(name, fs, k[1:], env)
			}
			if len(k)-1 > len(fs) {
				fail("E_ARITY: too many fields for %s", name)
			}
			keys := []string{}
			values := []*expr{}
			named := len(k) > 1 && k[1].Op == "named_arg"
			for i, v := range k[1:] {
				if (v.Op == "named_arg") != named {
					fail("E_TYPE: cannot mix positional and named record fields")
				}
				key := fs[i].Name
				if named {
					key = v.Value.(string)
					v = v.Operands[0]
				}
				keys = append(keys, key)
				values = append(values, v)
			}
			record := expression("record", keys, values...)
			record.Type = name
			return c.check(record, env, name)
		}
		if name == "read_bytes" && target.Op == "name" && env[name] == "" && c.funcs[name] == nil &&
			c.parser.edition == "0.39-preview" {
			if len(k) != 1 {
				fail("E_ARITY: read_bytes expects 0 arguments, got %d", len(k)-1)
			}
			c.effect("console")
			return &expr{Op: "core", Type: "List[Int]", Value: "stdin_bytes"}
		}
		// 0.38 uses a new public vocabulary but emits the original wire operations.
		canonicalWord := false
		if target.Op == "name" && env[name] == "" && c.funcs[name] == nil &&
			sourceProfiles()[c.parser.edition]["renamed_core_words"] {
			if word := sourceWords()[name]; word != "" {
				name = word
				canonicalWord = true
			} else if renamed := originalWords()[name]; renamed != "" {
				fail("E_NAME: %s was renamed to %s in B 0.38", name, renamed)
			}
		}
		if name == "from_json" {
			c.parser.feature("word_from_json")
			if sourceProfiles()[c.parser.edition]["json_context_optional"] {
				if len(k) != 2 {
					fail("E_ARITY: from_json expects 1 argument, got %d", len(k)-1)
				}
				if hint == "" {
					hint = "Any"
				}
			} else if len(k) != 2 || hint == "" {
				fail("E_TYPE: from_json needs one input and a target type")
			}
			v := c.check(k[1], env, "Text")
			expectType("Text", v.Type)
			op := "builtin_from_json"
			if c.parser.edition == "0.39-preview" {
				op = "builtin_from_json_preview"
			}
			return &expr{Op: op, Value: hint, Type: hint, Operands: []*expr{v}}
		}
		if f := c.funcs[name]; f != nil && !canonicalWord {
			if len(k)-1 != len(f.Parameters) {
				fail("E_ARITY: %s expects %d arguments", name, len(f.Parameters))
			}
			if c.effects[name] {
				c.effect("console")
			}
			target = &expr{Op: "name", Value: name, Type: "Function"}
			args := []*expr{target}
			for i, v := range k[1:] {
				want := f.Parameters[i].Type
				args = append(args, guardArgument(c.check(v, env, want), want, e.site, i+1))
			}
			c.verifyCall(f, args[1:])
			if f.Type == "" {
				fail("E_TYPE: %s needs a declared return type before its use", name)
			}
			return &expr{Op: "call", Type: f.Type, Operands: args}
		}
		if _, builtin := wordArity[name]; builtin && !colorWord(name) && (canonicalWord || env[name] != "Any") {
			feat := name
			switch name {
			case "contains":
				feat = "str_contains"
			case "starts_with":
				feat = "str_starts"
			case "ends_with":
				feat = "str_ends"
			case "split":
				feat = "str_split"
			case "replace":
				feat = "str_replace"
			case "to_fixed", "clamp":
				feat = "to_text"
			}
			c.parser.feature("word_" + feat)
		}
		if (name == "min" || name == "max") && len(k) == 2 {
			name += "_of"
		}
		args := []*expr{}
		for _, v := range k[1:] {
			args = append(args, c.check(v, env, ""))
		}
		if !canonicalWord && env[name] == "Any" {
			if c.activePure {
				fail("E_EFFECT: indirect call in pure function")
			}
			return &expr{Op: "call", Type: "Any", Operands: append([]*expr{c.check(target, env, "")}, args...)}
		}
		t := c.word(name, args)
		if name == "min" || name == "max" {
			for i, v := range args {
				args[i] = c.widen(v, t, "minmax")
			}
		}
		if c.parser.edition == "0.39-preview" && (name == "to_float" || name == "to_fixed" || name == "stdin_text" || name == "round_even" || name == "round_away") {
			name += "_preview"
		}
		return &expr{Op: "core", Type: t, Value: name, Operands: args}
	case "bind":
		local := env.local()
		if c.funcs[e.Value.(string)] != nil {
			fail("E_NAME: local binding hides a function")
		}
		bindHint := e.Type
		resolveFirst := c.parser.edition == "0.39-preview"
		if bindHint != "" && resolveFirst {
			// A contextual decoder must see the module's canonical
			// type, not the spelling of the caller's import alias.
			bindHint = c.resolve(bindHint)
		}
		v := c.check(k[0], env, bindHint)
		labels := c.summaryFields[v]
		if bindHint != "" {
			if !resolveFirst {
				bindHint = c.resolve(bindHint)
			}
			v = c.annotatedBinding(v, bindHint)
		}
		name := e.Value.(string)
		local[name] = v.Type
		child := c.hidePreviewFacts(name)
		if labels != nil {
			child.summaryNames = maps.Clone(child.summaryNames)
			child.summaryNames[name] = labels
		}
		if sourceProfiles()[c.parser.edition]["scoped_numeric_proofs"] {
			child.locals = c.locals.local()
			child.locals[name] = v.Type
			if v.Type == "Int" {
				if value, known := constantValue(v, c.constants, c.proofMachine()); known {
					child.constants = maps.Clone(child.constants)
					child.constants[name] = value
				}
			}
		}
		body := child.check(k[1], local, hint)
		e.Operands = []*expr{v, body}
		if fields := child.summaryFields[body]; fields != nil {
			c.summaryFields[e] = fields
		}
		e.Type = body.Type
		return e
	case "conditional":
		k[0] = c.booleanOperand(c.check(k[0], env, "Bool"))
		k[1] = c.check(k[1], c.narrowed(env, k[0], true), hint)
		k[2] = c.check(k[2], c.narrowed(env, k[0], false), hint)
		if sourceProfiles()[c.parser.edition]["conditional_dynamic_parity"] {
			// Infer only literal empty branches, never a dynamic value.
			for i := 1; i <= 2; i++ {
				empty, other := k[i], k[3-i]
				if len(empty.Operands) == 0 && ((empty.Op == "list" && strings.HasPrefix(other.Type, "List[")) || (empty.Op == "dict" && strings.HasPrefix(other.Type, "Dict["))) {
					empty.Type = other.Type
				}
			}
			e.Type = c.joinPreviewBranches(k[1].Type, k[2].Type)
		} else {
			e.Type = unify(k[1].Type, k[2].Type)
		}
		for i := 1; i <= 2; i++ {
			if k[i].Type == "Any" && e.Type != "Any" {
				k[i] = guardAs(k[i], e.Type)
			} else {
				k[i] = c.widenBranch(k[i], e.Type, "conditional")
			}
		}
		return e
	case "quantity", "as", "to":
		v := c.check(k[0], env, "")
		spec := e.Value.(string)
		if op == "as" && c.parser.tagged[spec] && !strings.Contains(v.Type, "^") {
			if v.Type != "Int" && v.Type != "Float" {
				fail("E_UNIT: tagging requires a scalar")
			}
			v.Type = v.Type + "[" + spec + "]"
			return v
		}
		if op == "to" && c.parser.edition == "0.39-preview" {
			return c.parser.convertTag(v, spec)
		}
		u := c.parser.measure(spec)
		t := dimName(u.dim)
		base, srcTag := descriptor(v.Type)
		if op == "to" && len(srcTag) == 1 && c.parser.tagged[srcTag[0]] && c.parser.tagged[spec] {
			old := c.parser.measure(srcTag[0])
			if dimName(old.dim) != t {
				fail("E_UNIT: cannot convert %s to %s", base, spec)
			}
			factor := new(big.Rat).Quo(old.factor, u.factor)
			if factor.Cmp(rat("1")) != 0 {
				v = scaleExpr(v, sourceUnit{factor, rat("0"), nil}, false)
				base = "Float"
			}
			v.Type = base + "[" + spec + "]"
			return v
		}
		if op == "to" {
			fail("E_UNIT: to needs a tagged numeric value")
		}
		if op == "quantity" {
			if v.Type != "Int" && v.Type != "Float" {
				fail("E_UNIT: a unit needs a scalar")
			}
			v = scaleExpr(v, u, false)
			v.Type = t
			return v
		}
		if v.Type != t {
			fail("E_UNIT: cannot convert %s to %s", v.Type, e.Value)
		}
		return scaleExpr(v, u, true)
	case "each":
		d := e.Value.(map[string]any)
		names := d["binders"].([]string)
		if len(names) == 2 && names[0] == names[1] {
			fail("E_NAME: duplicate binders")
		}
		for _, n := range names {
			c.checkPreviewBinder("for", n, env)
			if env[n] != "" || c.funcs[n] != nil {
				fail("E_NAME: binder hides %s", n)
			}
		}
		k[0] = c.check(k[0], env, "")
		base, args := descriptor(k[0].Type)
		local := env.local()
		child := c.withLocalScope()
		if base == "List" && len(names) == 1 {
			local[names[0]] = args[0]
		} else if base == "Dict" && (len(names) == 1 || len(names) == 2) {
			local[names[0]] = "Text"
			if len(names) == 2 {
				local[names[1]] = args[1]
			}
		} else if c.parser.edition == "0.39-preview" && base == "Any" {
			// A dynamic collection is checked once at iteration time.
			// The binder types remain unknown, including for mixed lists.
			for _, name := range names {
				local[name] = "Any"
			}
			d["source"] = "Any"
		} else {
			fail("E_TYPE: invalid iteration over %s", k[0].Type)
		}
		last := 1
		if d["shape"] == "dict" {
			last = 2
		}
		if len(k) > last+1 {
			g := child.booleanOperand(child.check(k[last+1], local, "Bool"))
			k[last+1] = g
			local = c.narrowed(local, g, true)
		}
		valueHint := ""
		if sourceProfiles()[c.parser.edition]["typed_list_comprehensions"] {
			base, args := descriptor(unwrappedSourceOption(hint))
			switch {
			case last == 1 && base == "List":
				valueHint = args[0]
			case last == 2 && base == "Dict":
				valueHint = args[1]
			}
			// Any gives no concrete shape, even when wrapped in Option.
			if unwrappedSourceOption(valueHint) == "Any" {
				valueHint = ""
			}
		}
		for i := 1; i < last; i++ {
			k[i] = child.check(k[i], local, "")
		}
		k[last] = child.check(k[last], local, valueHint)
		if last == 2 {
			if c.parser.edition == "0.39-preview" {
				k[1] = guardAs(k[1], "Text")
			} else {
				expectType("Text", k[1].Type)
			}
			e.Type = "Dict[Text, " + k[2].Type + "]"
		} else {
			e.Type = "List[" + k[1].Type + "]"
		}
		return e
	case "record_with":
		if sourceProfiles()[c.parser.edition]["record_update_parity"] {
			return c.checkRecordUpdate(e, env)
		}
	case "summarize":
		return c.checkSummary(e, env, hint)
	case "history_count":
		d := e.Value.(map[string]any)
		k[0] = c.check(k[0], env, "")
		if !strings.HasPrefix(k[0].Type, "List[") {
			fail("E_TYPE: history expects a list")
		}
		local := env.local()
		past, current := d["past"].(string), d["current"].(string)
		c.checkPreviewBinder("history", past, local)
		local[past] = itemType(k[0].Type)
		c.checkPreviewBinder("history", current, local)
		local[current] = itemType(k[0].Type)
		child := c.withLocalScope()
		k[1] = child.check(k[1], local, "Bool")
		expectType("Bool", k[1].Type)
		e.Type = "Int"
		return e
	}
	optionFlow := sourceProfiles()[c.parser.edition]["flow_option_operands"]
	if optionFlow && (op == "and" || op == "or") {
		k[0] = c.check(k[0], env, "")
		k[1] = c.check(k[1], c.narrowed(env, k[0], op == "and"), "")
	} else {
		elementHint := ""
		if op == "list" && sourceProfiles()[c.parser.edition]["typed_list_literals"] {
			if base, args := descriptor(unwrappedSourceOption(hint)); base == "List" {
				// Any (also under Option) describes no concrete record
				// shape. Keep ordinary element inference in that context.
				if unwrappedSourceOption(args[0]) != "Any" {
					elementHint = args[0]
				}
			}
		}
		dictValueHint := ""
		if op == "dict" && sourceProfiles()[c.parser.edition]["typed_dict_literals"] {
			if base, args := descriptor(unwrappedSourceOption(hint)); base == "Dict" && len(args) == 2 {
				if unwrappedSourceOption(args[1]) != "Any" {
					dictValueHint = args[1]
				}
			}
		}
		for i, v := range k {
			valueHint := elementHint
			if op == "dict" && i%2 == 1 {
				valueHint = dictValueHint
			}
			k[i] = c.check(v, env, valueHint)
		}
	}
	switch op {
	case "neg":
		if !isNumericType(k[0].Type) {
			fail("E_TYPE: negation expects a number")
		}
		if k[0].Type == "Float[Tabs^1]" {
			fail("E_UNIT: cannot negate an absolute temperature")
		}
		e.Type = k[0].Type
	case "not", "and", "or":
		for i, v := range k {
			k[i] = c.booleanOperand(v)
		}
		e.Type = "Bool"
	case "cmp", "example":
		if sourceProfiles()[c.parser.edition]["order_cmp_checks"] && op == "cmp" && e.Value != "==" && e.Value != "!=" {
			if !supportsSourceOrdering(k[0].Type) || !supportsSourceOrdering(k[1].Type) {
				fail("E_TYPE: Operator %s cannot order %s and %s", e.Value, k[0].Type, k[1].Type)
			}
		}
		zeroDimension := func(a, b *expr) bool {
			return strings.Contains(a.Type, "^") && intLiteral(b) != nil && intLiteral(b).Sign() == 0
		}
		if k[0].Type != "None" && k[1].Type != "None" && !zeroDimension(k[0], k[1]) && !zeroDimension(k[1], k[0]) {
			a, b := k[0].Type, k[1].Type
			if strings.HasPrefix(a, "$record") && strings.HasPrefix(b, "Dict[") {
				for _, f := range c.records[a] {
					expectType(itemType(b), f.Type)
				}
			} else if strings.HasPrefix(b, "$record") && strings.HasPrefix(a, "Dict[") {
				for _, f := range c.records[b] {
					expectType(itemType(a), f.Type)
				}
			} else {
				unify(a, b)
			}
		}
		e.Type = "Bool"
	case "contains":
		base, args := descriptor(k[1].Type)
		switch base {
		case "List":
			// Membership compares existing values rather than assigning the
			// needle to the list's element type. Don't convert either value.
			if !sourceProfiles()[c.parser.edition]["list_membership_parity"] || !assignable(k[0].Type, args[0]) {
				expectType(args[0], k[0].Type)
			}
		case "Dict":
			if c.parser.edition == "0.39-preview" {
				// Optional or dynamic keys can be absent or non-text at
				// runtime; don't coerce them into a real dictionary key.
				if !assignable(k[0].Type, "Text") && !assignable("Text", k[0].Type) {
					expectType("Text", k[0].Type)
				}
				e.Op = "dict_key_contains_preview"
			} else {
				expectType("Text", k[0].Type)
			}
		case "Text":
			expectType("Text", k[0].Type)
		default:
			fail("E_TYPE: expected a collection")
		}
		e.Type = "Bool"
	case "coalesce":
		profile := sourceProfiles()[c.parser.edition]
		join := func(left, right string) string {
			if profile["guard_coalesce_fallback"] {
				if left == "Any" {
					// The fallback does not constrain a present dynamic value.
					return "Any"
				}
				l, _ := descriptor(left)
				r, _ := descriptor(right)
				if l == r && (l == "List" || l == "Dict") ||
					anonymousShape(left) && anonymousShape(right) {
					// Retain the shared collection or anonymous record shape.
					common := previewBranchTypeWith(left, right, c.previewShapeJoin)
					if common == "Any" {
						fail("E_TYPE: incompatible %s and %s", left, right)
					}
					return common
				}
			}
			return unify(left, right)
		}
		a := k[0].Type
		if !strings.HasPrefix(a, "Option[") {
			if a == "None" && !sourceProfiles()[c.parser.edition]["widen_literal_none"] {
				e.Type = k[1].Type
				return e
			}
			join(a, k[1].Type)
			return k[0]
		}
		inner := itemType(a)
		if profile["guard_coalesce_fallback"] && len(k[1].Operands) == 0 {
			kind, _ := descriptor(inner)
			if (kind == "List" && k[1].Op == "list") || (kind == "Dict" && k[1].Op == "dict") {
				// An empty literal has no competing element evidence.
				k[1].Type = inner
			}
		}
		right := k[1].Type
		switch {
		case right == "None":
			e.Type = a
		case strings.HasPrefix(right, "Option["):
			e.Type = option(join(inner, itemType(right)))
		default:
			e.Type = join(inner, right)
		}
		k[0] = c.widen(k[0], option(e.Type), "coalesce")
		if right == "Any" && e.Type != "Any" && profile["guard_coalesce_fallback"] {
			// Like the reference checker, apply the inferred type to the
			// fallback itself, not to the result or the taken-left branch.
			k[1] = guardAs(k[1], e.Type)
		} else {
			k[1] = c.widen(k[1], e.Type, "coalesce")
		}
	case "add", "sub", "mul", "div", "mod":
		a, b := k[0].Type, k[1].Type
		if op == "div" || op == "mod" {
			if v, yes := constantValue(k[1], c.constants, c.proofMachine()); yes && equal(v, integer(0)) {
				fail("E_DIV_ZERO: guaranteed division by zero")
			}
		}
		if op == "add" && strings.HasPrefix(a, "List[") && strings.HasPrefix(b, "List[") {
			e.Type = unify(a, b)
			for i, v := range k {
				k[i] = c.widen(v, e.Type, "concat")
			}
			return e
		}
		if op == "add" && a == "Text" && b == "Text" {
			e.Type = a
			break
		}
		if !isNumericType(a) || !isNumericType(b) {
			fail("E_TYPE: %s expects numbers (%s, %s)", op, a, b)
		}
		tag := func(t string) string {
			_, args := descriptor(t)
			if len(args) == 1 && c.parser.tagged[args[0]] {
				return args[0]
			}
			return ""
		}
		at, bt := tag(a), tag(b)
		if (op == "mul" || op == "div") && (at != "" || bt != "") {
			switch {
			case at != "" && (b == "Int" || b == "Float"):
				e.Type = a
			case bt != "" && op == "mul" && (a == "Int" || a == "Float"):
				e.Type = b
			case at == bt && op == "div":
				e.Type = "Float"
			default:
				fail("E_UNIT: incompatible tagged operands %s, %s", a, b)
			}
			break
		}
		if op == "add" || op == "sub" || op == "mod" {
			if zeroQuantity(k[0], b) {
				a = b
			}
			if zeroQuantity(k[1], a) {
				b = a
			}
		}
		da, db := fromDimName(a), fromDimName(b)
		if op == "mul" || op == "div" {
			if da["Tabs"] != 0 || db["Tabs"] != 0 {
				fail("E_UNIT: absolute temperatures cannot be multiplied or divided")
			}
			sign := 1
			if op == "div" {
				sign = -1
			}
			e.Type = dimName(dimensions(da, db, sign))
			if op == "mul" && a == "Int" && b == "Int" {
				e.Type = "Int"
			}
		} else if a == "Float[Tabs^1]" || b == "Float[Tabs^1]" {
			switch {
			case a == b && op == "sub":
				e.Type = "Float[K^1]"
			case a == "Float[Tabs^1]" && b == "Float[K^1]" && (op == "add" || op == "sub"):
				e.Type = a
			case a == "Float[K^1]" && b == "Float[Tabs^1]" && op == "add":
				e.Type = b
			default:
				fail("E_UNIT: incompatible absolute temperatures")
			}
		} else {
			e.Type = unify(a, b)
		}
		folded := foldQuantity(e)
		if sourceProfiles()[c.parser.edition]["decimal_money"] && folded.Op != "literal" && (op == "add" || op == "sub" || op == "mul") {
			d := fromDimName(folded.Type)
			if len(d) == 1 {
				for code, exp := range d {
					if exp == 1 && c.parser.currencies[code] {
						return &expr{Op: "core", Type: folded.Type, Value: "money_" + op, Operands: folded.Operands}
					}
				}
			}
		}
		return folded
	case "list":
		t := "Any"
		for _, v := range k {
			if strings.Contains(v.Type, "^") {
				fail("E_UNIT: convert a quantity before putting it in a list")
			}
			t = unifySource(t, v.Type, c.parser.edition == "0.39-preview")
		}
		for i, v := range k {
			k[i] = c.widen(v, t, "list")
		}
		e.Type = "List[" + t + "]"
	case "dict":
		t := "Any"
		for i, v := range k {
			if i%2 == 0 {
				expectType("Text", v.Type)
			} else {
				t = unifySource(t, v.Type, c.parser.edition == "0.39-preview")
			}
		}
		for i := 1; i < len(k); i += 2 {
			k[i] = c.widen(k[i], t, "dict")
		}
		e.Type = "Dict[Text, " + t + "]"
	case "subscript":
		base, args := descriptor(k[0].Type)
		switch base {
		case "List":
			k[1] = c.subscriptKey(k[1], "Int")
			e.Op = "index"
			e.Type = option(args[0])
		case "Dict":
			k[1] = c.subscriptKey(k[1], "Text")
			e.Op = "lookup"
			e.Type = option(args[1])
		default:
			fs := c.records[base]
			if len(fs) == 0 || !strings.HasPrefix(base, "$record") {
				fail("E_TYPE: %s has no index", base)
			}
			preview := sourceProfiles()[c.parser.edition]["record_known_key_types"]
			if preview {
				k[1] = guardAs(k[1], "Text")
				var known any
				switch k[1].Op {
				case "literal":
					known = k[1].Value
				case "name":
					// Global let bindings are immutable. Do not infer named
					// keys in nested scopes where a local may shadow one.
					if !c.inLocalScope {
						if n, ok := k[1].Value.(string); ok {
							known = c.constants[n]
						}
					}
				}
				if key, ok := known.(string); ok {
					for _, f := range fs {
						if f.Name == key {
							// A known key selects exactly one field, even when
							// the record has fields of different types.
							e.Op = "lookup"
							e.Type = option(f.Type)
							return e
						}
					}
				}
			} else {
				expectType("Text", k[1].Type)
			}
			t := fs[0].Type
			for _, f := range fs[1:] {
				if preview {
					// An unknown key can select any declared field. Keep
					// heterogeneous leaves dynamic, not falsely concrete.
					t = previewBranchTypeWith(t, f.Type, c.previewShapeJoin)
				} else {
					t = unify(t, f.Type)
				}
			}
			e.Op = "lookup"
			e.Type = option(t)
		}
	case "attribute":
		if k[0].Type == "Any" {
			e.Op = "field"
			e.Type = "Any"
			return e
		}
		n := e.Value.(string)
		fields := c.records[k[0].Type]
		labels := c.summaryFields[k[0]]
		if labels != nil {
			fields = labels
		}
		for _, f := range fields {
			if f.Name == n {
				e.Op = "field"
				e.Type = f.Type
				return e
			}
		}
		if labels != nil {
			fail("E_NAME: Summary has no field %s", n)
		}
		fail("E_TYPE: %s has no field %s", k[0].Type, n)
	case "record", "record_equals", "record_with":
		names := e.Value.([]string)
		// In Preview, an anonymous literal can acquire a declared
		// record type from its context. Retain the literal's evaluation
		// order first; the typed guard normalizes the resulting value.
		context := unwrappedSourceOption(hint)
		_, declaredContext := c.records[context]
		contextual := c.parser.edition == "0.39-preview" && op != "record_with" &&
			e.Type == "" && declaredContext && !anonymousShape(context)
		namedLiteral := op == "record_equals" && e.Type != ""
		if op == "record_equals" && (hint == "" || contextual || namedLiteral) {
			// The reference checker visits operands in source order,
			// then emits equals literals in field-name order.
			type entry struct {
				name  string
				value *expr
			}
			fields := make([]entry, len(names))
			for i, name := range names {
				fields[i] = entry{name, k[i]}
			}
			slices.SortStableFunc(fields, func(a, b entry) int { return strings.Compare(a.name, b.name) })
			for i, f := range fields {
				names[i], k[i] = f.name, f.value
			}
		}
		if op == "record_equals" {
			op, e.Op = "record", "record"
		}
		start := 0
		target := hint
		if op == "record" && sourceProfiles()[c.parser.edition]["record_constructor_parity"] {
			for {
				kind, nested := descriptor(target)
				if kind != "Option" || len(nested) != 1 {
					break
				}
				target = nested[0]
			}
		}
		if e.Type != "" {
			target = e.Type
		}
		if op == "record_with" {
			target = k[0].Type
			start = 1
		}
		actual := map[string]string{}
		for i, n := range names {
			if _, ok := actual[n]; ok {
				fail("E_TYPE: duplicate field %s", n)
			}
			actual[n] = k[i+start].Type
		}
		valid := func(fs []field) bool {
			if op == "record" {
				for _, f := range fs {
					if _, ok := actual[f.Name]; !ok && !strings.HasPrefix(f.Type, "Option[") {
						return false
					}
				}
			}
			matched := 0
			for _, f := range fs {
				if v, ok := actual[f.Name]; ok {
					if !assignable(f.Type, v) {
						return false
					}
					matched++
				}
			}
			return matched == len(actual)
		}
		if target == "" {
			for n, fs := range c.records {
				// A synthetic join describes existing values; it is not
				// another candidate for inferring a new literal's type.
				if !c.joinedShapes[n] && valid(fs) {
					if target != "" {
						fail("E_TYPE: ambiguous record fields")
					}
					target = n
				}
			}
		}
		if target == "" && op == "record" {
			var fs []field
			for _, k := range names {
				fs = append(fs, field{k, actual[k]})
			}
			target = c.shape(fs)
			delete(c.joinedShapes, target)
		}
		fs, exists := c.records[target]
		if !exists || !valid(fs) {
			fail("E_TYPE: invalid record fields for %s", target)
		}
		e.Type = target
		if contextual || namedLiteral {
			return &expr{Op: "guard", Type: target, Operands: []*expr{e}}
		}
	default:
		fail("E_SOURCE: unsupported expression %s", op)
	}
	return e
}

func unwrappedSourceOption(hint string) string {
	for {
		kind, nested := descriptor(hint)
		if kind != "Option" || len(nested) != 1 {
			return hint
		}
		hint = nested[0]
	}
}

func compileSource(file, source, edition string, libs map[string]*program) (*program, map[string]string) {
	return compileSourceWithImports(file, source, edition, libs, nil)
}

func compileSourceWithImports(file, source, edition string, libs map[string]*program, readImport func(string) ([]byte, error)) (*program, map[string]string) {
	return compileWithReader(file, source, edition, libs, readImport, readImport != nil)
}
func compileWithReader(file, source, edition string, libs map[string]*program, readImport func(string) ([]byte, error), isolate bool) (*program, map[string]string) {
	units, dims, currencies := sourceUnits()
	p := sourceParser{tokens: lex(source, file, edition), file: file, edition: edition, units: units, currencies: currencies, pure: map[string]bool{}, readImport: readImport, scopedImports: isolate}
	p.tagged = map[string]bool{"codepoints": true, "utf16_units": true, "utf8_bytes": true}
	for feature := range sourceProfiles()[edition] {
		if name, ok := strings.CutPrefix(feature, "visual_tag_"); ok {
			p.tagged[name] = true
		}
	}
	if edition == "0.39-preview" {
		p.initPreviewUnits(&unitVocabulary{units, p.tagged})
	}
	p.domains = map[string][]any{}
	p.groups = map[string]sourceGroup{}
	p.facts = map[string][]sourceFact{}
	p.acquired = map[string]bool{}
	p.additions = map[string][][]*expr{}
	p.keeping = map[string][]string{}
	p.guarded = map[string][][]*expr{}

	pr := p.read()
	p.expandDecisions(pr)
	c := checker{constants: map[string]any{}, parser: &p, program: pr, funcs: map[string]*stmt{}, records: map[string][]field{}, joinedShapes: map[string]bool{}, enums: map[string]enumDecl{}, dimensions: dims, effects: map[string]bool{}}
	if p.edition == "0.39-preview" {
		c.summaryFields = make(map[*expr][]field)
		c.summaryNames = make(map[string][]field)
	}
	for _, ed := range pr.Enums {
		if ed.Name == "Color" && p.edition == "0.39-preview" {
			fail("E_TYPE: Type Color is already defined")
		}
		if _, ok := c.enums[ed.Name]; ok || slices.Contains([]string{"List", "Dict", "Option", "Int", "Text", "Bool", "Float", "Any", "None"}, ed.Name) {
			fail("E_NAME: duplicate enum %s", ed.Name)
		}
		c.enums[ed.Name] = ed
	}
	for _, r := range pr.Records {
		if r.Name == "Color" && p.edition == "0.39-preview" {
			fail("E_TYPE: Type Color is already defined")
		}
		if _, ok := c.records[r.Name]; ok || c.enums[r.Name].Name != "" || slices.Contains([]string{"List", "Dict", "Option", "Int", "Text", "Bool", "Float", "Any", "None"}, r.Name) {
			fail("E_NAME: duplicate record %s", r.Name)
		}
		c.records[r.Name] = r.Fields
	}
	for i := range pr.Enums {
		seen := map[string]bool{}
		for j, v := range pr.Enums[i].Variants {
			if seen[v.Name] {
				fail("E_NAME: duplicate variant %s in enum %s", v.Name, pr.Enums[i].Name)
			}
			seen[v.Name] = true
			for k, f := range v.Fields {
				pr.Enums[i].Variants[j].Fields[k].Type = c.resolve(f.Type)
			}
		}
		c.enums[pr.Enums[i].Name] = pr.Enums[i]
	}
	// Unit erasure in the reference reader tracks a field's physical
	// dimension by name inside each module. Keep modules independent after
	// flattening and compare resolved dimensions so type aliases agree.
	type fieldScope struct{ file, name string }
	fieldDimensions := map[fieldScope]string{}
	for _, r := range pr.Records {
		seen := map[string]bool{}
		for i, f := range r.Fields {
			if seen[f.Name] {
				fail("E_NAME: duplicate field %s", f.Name)
			}
			seen[f.Name] = true
			r.Fields[i].Type = c.resolve(f.Type)
			if edition == "0.39-preview" {
				key := fieldScope{r.sourceFile, f.Name}
				dimension := r.Fields[i].Type
				if !strings.Contains(dimension, "^") {
					dimension = ""
				}
				if previous, ok := fieldDimensions[key]; ok && previous != dimension {
					fail("E_UNIT: field %s must have one dimension within a module", f.Name)
				}
				fieldDimensions[key] = dimension
			}
		}
	}
	c.checkRecordCycles()
	// Imported declarations remain isolated in their original module. Only their
	// signatures enter this source checker; private names cannot shadow the client.
	imported, links := c.libraryCalls(libs)
	env := types{}
	c.globals = env
	// Reuse a separate function scope as top-level bindings grow. The
	// expression checker copies it for nested scopes; after each function
	// strip only its parameters and implicit postcondition result.
	functionScope := types{}
	for i := range imported {
		f := &imported[i]
		c.funcs[f.Name] = f
	}
	for i := range pr.Statements {
		s := &pr.Statements[i]
		switch s.Op {
		case "fn":
			if c.funcs[s.Name] != nil || env[s.Name] != "" {
				fail("E_NAME: duplicate %s", s.Name)
			}
			c.funcs[s.Name] = s
			local := functionScope
			params := map[string]bool{}
			for i, f := range s.Parameters {
				if params[f.Name] {
					fail("E_NAME: duplicate parameter %s", f.Name)
				}
				params[f.Name] = true
				if sourceProfiles()[p.edition]["scoped_numeric_proofs"] &&
					(env[f.Name] != "" || (f.Name != s.Name && c.funcs[f.Name] != nil) || strings.HasPrefix(f.Name, "_b_")) {
					fail("E_NAME: parameters cannot shadow existing names or runtime internals")
				}
				t := c.resolve(f.Type)
				s.Parameters[i].Type = t
				local[f.Name] = t
			}
			if s.Type != "" {
				s.Type = c.resolve(s.Type)
			}
			c.locals = types{}
			for _, f := range s.Parameters {
				c.locals[f.Name] = f.Type
			}
			c.activePure = p.pure[s.Name]
			argNames := make([]string, len(s.Parameters))
			for i, arg := range s.Parameters {
				argNames[i] = arg.Name
			}
			bodyChecker := c.hidePreviewFacts(argNames...)
			if s.Requires != nil {
				s.Requires = bodyChecker.check(s.Requires, local, "Bool")
				expectType("Bool", s.Requires.Type)
			}
			s.Expression = bodyChecker.check(s.Expression, local, s.Type)
			if s.Type == "" {
				s.Type = s.Expression.Type
			} else {
				s.Expression = c.annotatedValue(s.Expression, s.Type)
			}
			if s.Ensures != nil {
				local["result"] = s.Type
				postChecker := bodyChecker.hidePreviewFacts("result")
				s.Ensures = postChecker.check(s.Ensures, local, "Bool")
				expectType("Bool", s.Ensures.Type)
			}
			c.verifyContracts(s)
			c.checkAddedContracts(s)
			c.activePure = false
			c.effects[s.Name] = hasIO(s.Expression, c.effects, true)
			for _, param := range s.Parameters {
				restoreSourceType(local, env, param.Name)
			}
			if s.Ensures != nil {
				restoreSourceType(local, env, "result")
			}
		case "let":
			if c.funcs[s.Name] != nil || env[s.Name] != "" {
				fail("E_NAME: duplicate %s", s.Name)
			}
			if s.Type != "" {
				s.Type = c.resolve(s.Type)
			}
			s.Expression = c.check(s.Expression, env, s.Type)
			if s.Type != "" {
				s.Expression = c.annotatedBinding(s.Expression, s.Type)
			} else if fields := c.summaryFields[s.Expression]; fields != nil {
				c.summaryNames[s.Name] = fields
			}
			s.Type = s.Expression.Type
			env[s.Name] = s.Type
			functionScope[s.Name] = s.Type
			if v, ok := constantValue(s.Expression, c.constants, c.proofMachine()); ok {
				c.constants[s.Name] = v
			}
		case "assert", "print", "probe", "example_check":
			s.Expression = c.check(s.Expression, env, "")
			if s.Op == "assert" {
				if v, ok := constantValue(s.Expression, c.constants, c.proofMachine()); ok && v == false {
					fail("E_ASSERT: assertion is statically false")
				}
			}
			if s.Op == "print" {
				if strings.Contains(s.Expression.Type, "^") {
					fail("E_UNIT: convert the quantity before printing")
				}
				c.effect("console")
			} else {
				expectType("Bool", s.Expression.Type)
			}
		}
	}
	for _, row := range p.pending {
		f := c.funcs[row.name]
		if f == nil {
			fail("E_HANDOFF: unknown function %s", row.name)
		}
		local := env.local()
		argNames := make([]string, len(f.Parameters))
		for i, param := range f.Parameters {
			local[param.Name] = param.Type
			argNames[i] = param.Name
		}
		child := c.hidePreviewFacts(argNames...)
		cond := child.check(row.cond, local, "Bool")
		expectType("Bool", cond.Type)
		allowed := map[string]bool{}
		for _, arg := range f.Parameters {
			if arg.Type != "Any" {
				allowed[arg.Name] = true
			}
		}
		contractNames(cond, allowed)
		next := child.check(row.value, local, f.Type)
		expectType(f.Type, next.Type)
		fallback := f.Expression
		if fallback.Op == "guard" {
			fallback = fallback.Operands[0]
		}
		if joined := unify(next.Type, fallback.Type); joined != fallback.Type && joined != f.Type {
			fail("E_HANDOFF: next changes the existing fallback conversion in %s", f.Name)
		}
	}
	for i := range pr.Statements {
		f := &pr.Statements[i]
		if f.Op == "fn" {
			f.API = []string{f.Type}
			for _, param := range f.Parameters {
				f.API = append(f.API, param.Type)
			}
		}
	}
	c.checkKeeping()
	c.checkFacts()
	if p.preloaded > 0 {
		// The reference reader checks an imported module's top-level
		// commands without running them as part of the client.
		kept := slices.DeleteFunc(pr.Statements[:p.preloaded], func(s stmt) bool {
			return s.Op == "print" || s.Op == "assert" || s.Op == "probe"
		})
		pr.Statements = append(kept, pr.Statements[p.preloaded:]...)
	}
	pr.Statements = append(imported, pr.Statements...)
	return pr, links
}
func hasIO(e *expr, effects map[string]bool, includeBuiltins bool) bool {
	if e == nil {
		return false
	}
	if (e.Op == "core" || includeBuiltins && e.Op == "builtin") &&
		(e.Value == "stdin_text" || e.Value == "stdin_text_preview" || e.Value == "stdin_bytes" || e.Value == "read_line") {
		return true
	}
	if e.Op == "call" && len(e.Operands) > 0 && effects[e.Operands[0].Value.(string)] {
		return true
	}
	for _, v := range e.Operands {
		if hasIO(v, effects, includeBuiltins) {
			return true
		}
	}
	return false
}
