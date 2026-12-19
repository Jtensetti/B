package main

import (
	"bufio"
	"encoding/json"
	"fmt"
	"io"
	"math"
	"math/big"
	"strings"
)

type scope struct {
	parent *scope
	values map[string]any
	slots  []localSlot
}

func (s *scope) child() *scope { return &scope{parent: s, values: map[string]any{}} }
func (s *scope) get(name string) any {
	v := s.raw(name)
	switch xs := v.(type) {
	case *packedInts:
		return xs.materialize()
	case *storedOctets:
		return xs.materialize()
	}
	return v
}
func (s *scope) raw(name string) any {
	v, ok := s.lookup(name)
	if !ok {
		fail("E_NAME: undefined %s", name)
	}
	return v
}
func (s *scope) lookup(name string) (any, bool) {
	for ; s != nil; s = s.parent {
		if s.slots != nil {
			// A repeated binder or postcondition result shadows the previous slot.
			for i := len(s.slots) - 1; i >= 0; i-- {
				if s.slots[i].name == name {
					return s.slots[i].value, true
				}
			}
			continue
		}
		if v, ok := s.values[name]; ok {
			return v, true
		}
	}
	return nil, false
}

type machine struct {
	scan               *rowScan
	batch              *rowBatch
	freeScopes         []*scope
	integers           *[smallIntegerCount]*big.Int
	work               *int
	global             *scope
	records            map[string][]field
	recordKeys         map[string][]string
	parameterOrders    [4]*parameterOrder
	parameterOrderNext uint8
	enums              map[string]map[string][]field
	in                 *bufio.Reader
	inputSource        io.Reader
	out                io.Writer
	rules              int
	preview            bool
	guardParameters    bool
	native             nativePlanCache
	rowFilters         map[*expr]rowPredicate
	literals           map[json.Number]any
	textLists          map[*expr]any
	links              map[string]boundFunction
}

func execute(p *program, input io.Reader, output io.Writer) {
	instantiateWithInput(p, bufio.NewReader(input), input, output)
}

type boundFunction struct {
	owner    *machine
	function *stmt
}

func instantiate(p *program, input *bufio.Reader, output io.Writer) *machine {
	return instantiateWithInput(p, input, nil, output)
}

func instantiateWithInput(p *program, input *bufio.Reader, source io.Reader, output io.Writer) *machine {
	m := machine{global: (&scope{}).child(), records: map[string][]field{}, enums: map[string]map[string][]field{}, in: input, inputSource: source, out: output, rules: p.Rules, preview: p.Edition == "0.39-preview", guardParameters: p.Version >= 2 && !p.LegacyParameters, literals: map[json.Number]any{}, links: map[string]boundFunction{}}
	modules := map[string]*machine{}
	for alias, module := range p.Modules {
		modules[alias] = instantiateWithInput(module, input, source, output)
	}
	for name, target := range p.Links {
		alias, member, _ := strings.Cut(target, ".")
		owner := modules[alias]
		m.links[name] = boundFunction{owner, owner.global.get(member).(*stmt)}
	}
	for _, r := range p.Records {
		m.records[r.Name] = r.Fields
	}
	for _, ed := range p.Enums {
		vm := map[string][]field{}
		for _, v := range ed.Variants {
			vm[v.Name] = v.Fields
		}
		m.enums[ed.Name] = vm
	}
	var uses packedReads
	var consumers projectionUses
	for i := 0; i < len(p.Statements); i++ {
		if m.preview && m.work == nil && m.takePackedOrder(p.Statements, i, &uses) {
			continue
		}
		if (m.preview || p.Edition == "0.38") && m.work == nil && len(p.Modules) == 0 && len(p.Links) == 0 {
			if consumed := m.tryFusedJSONFold(p.Statements, i); consumed != 0 {
				i += consumed - 1
				continue
			}
		}
		s := &p.Statements[i]
		switch s.Op {
		case "fn":
			m.global.values[s.Name] = s
		case "let":
			if m.work == nil && consumers.bind(p, s, m.global) {
				continue
			}
			m.global.values[s.Name] = m.binding(s.Expression, m.global)
		case "print":
			if _, err := fmt.Fprintln(output, render(m.eval(s.Expression, m.global), "print")); err != nil {
				fail("E_IO: %v", err)
			}
		case "assert":
			if !m.eval(s.Expression, m.global).(bool) {
				fail("E_ASSERT: B assertion failed")
			}
		case "example_check":
			if !m.eval(s.Expression, m.global).(bool) {
				fail("E_EXAMPLE: %s", s.Target)
			}
		}
	}
	return &m
}
func (m *machine) callNative(e *expr, args []any) any {
	value := m.native.invoke(e, args)
	if m.preview && e.Type == "Float" {
		if x, ok := value.(float64); !ok || math.IsNaN(x) || math.IsInf(x, 0) {
			fail("E_NATIVE_ABI: native function returned a non-finite Float")
		}
	}
	return value
}

func (m *machine) call(f *stmt, args []any) any {
	require(len(args) == len(f.Parameters), "wrong function arity")
	target, linked := m.links[f.Name]
	// Only a closed, total scan can replace the call. The planner checks
	// each nested declaration and every actual element before execution.
	if m.preview && m.work == nil && m.guardParameters && !linked && f.Type == "Int" &&
		f.Requires == nil && f.Ensures == nil && len(args) <= 2 && m.global != nil && f.Expression != nil {
		if n := m.rowCall(f, args); n != nil {
			return n
		}
	}
	// An exact read-only C string leaf only forwards its checked Text
	// argument. It does not need either interpreter parameter scope.
	if m.preview && m.work == nil && m.guardParameters && nativeCStringSignature(f) {
		owner, leaf := m, f
		if linked {
			owner, leaf = target.owner, target.function
		}
		if _, forwarded := owner.links[leaf.Name]; !forwarded && owner.work == nil &&
			owner.guardParameters && isNativeCStringLeaf(leaf) {
			return owner.native.invoke(leaf.Expression, []any{m.guard(args[0], "Text")})
		}
	}
	// Exact floating-point native leaves are pure argument forwarding.
	// Keep the ordinary parameter guards and native ABI validation.
	if m.preview && m.work == nil && m.guardParameters && nativeFloatSignature(f) {
		owner, leaf := m, f
		if linked {
			owner, leaf = target.owner, target.function
		}
		if _, forwarded := owner.links[leaf.Name]; !forwarded && owner.work == nil &&
			owner.guardParameters && len(args) == len(leaf.Parameters) && isNativeFloatLeaf(leaf) {
			// Linked calls first check the caller's edition, then pass
			// the original arguments through the provider's own rules.
			if linked {
				for _, arg := range args {
					m.guard(arg, "Float")
				}
			}
			var passed [2]any
			for i, arg := range args {
				passed[i] = owner.guard(arg, "Float")
			}
			return owner.callNative(leaf.Expression, passed[:len(args)])
		}
	}
	// The link normally validates arguments before the callee repeats the
	// same validation. This exact, contract-free native byte ABI cannot
	// see the wrapper's local copy, so let its guarded callee validate once.
	if linked && m.guardParameters && target.owner.guardParameters &&
		nativeByteSignature(f) && isNativeByteLeaf(target.function) && len(f.Parameters) == len(target.function.Parameters) {
		if _, forwarded := target.owner.links[target.function.Name]; !forwarded {
			return target.owner.call(target.function, args)
		}
	}
	readOnlyBytes := m.guardParameters && !linked && isNativeByteLeaf(f)
	width := len(f.Parameters)
	if f.Ensures != nil {
		width++
	}
	local := m.localScope(m.global, width)
	defer m.releaseScope(local)
	for i, p := range f.Parameters {
		v := args[i]
		if m.guardParameters {
			if readOnlyBytes && i == len(f.Parameters)-1 {
				m.checkReadOnlyIntList(args[i])
			} else {
				v = m.guardParameter(args[i], p.Type)
			}
		}
		local.setSlot(i, p.Name, v)
	}
	if f.Requires != nil && !m.eval(f.Requires, local).(bool) {
		fail("E_CONTRACT: Precondition of %s failed", f.Name)
	}
	var v any
	if linked {
		v = target.owner.call(target.function, args)
	} else {
		v = m.eval(f.Expression, local)
	}
	if f.Ensures != nil {
		local.setSlot(len(f.Parameters), "result", v)
		if !m.eval(f.Ensures, local).(bool) {
			fail("E_CONTRACT: Postcondition of %s failed", f.Name)
		}
	}
	return v
}

// Runtime numbers are immutable inputs to arithmetic; reducers own
// their separate mutable accumulators. Keep a bounded, per-machine cache for
// repeated AST literals without changing evaluation order or Comb bytes.
func (m *machine) numericLiteral(n json.Number) any {
	if v, ok := m.literals[n]; ok {
		return v
	}
	v := number(n)
	if m.literals != nil && len(m.literals) < 256 {
		m.literals[n] = v
	}
	return v
}

// Only lists of immutable text literals can share storage here. Evaluate
// every operand in order on the first visit, including effects and errors.
// Numbers, variables and computed values always use ordinary evaluation.
func (m *machine) textList(e *expr, s *scope) any {
	values := make([]any, len(e.Operands))
	static := true
	for i, item := range e.Operands {
		values[i] = m.eval(item, s)
		_, text := item.Value.(string)
		static = static && item.Op == "literal" && text
	}
	if !static {
		return values
	}
	if m.textLists == nil {
		m.textLists = make(map[*expr]any)
	}
	var result any = values
	m.textLists[e] = result
	return result
}

func listIndex(n *big.Int, size int) int {
	if !n.IsInt64() {
		return -1
	}
	i := n.Int64()
	if i < 0 {
		i += int64(size)
	}
	if i < 0 || i >= int64(size) {
		return -1
	}
	return int(i)
}

func (m *machine) eval(e *expr, s *scope) any {
	if m.work != nil {
		*m.work--
		if *m.work < 0 {
			fail("E_LIMIT: scalar comparison work budget")
		}
	}
	a := e.Operands
	arg := func(i int) any { return m.eval(a[i], s) }
	args := func(start int) []any {
		r := make([]any, len(a)-start)
		for i := range r {
			r[i] = arg(i + start)
		}
		return r
	}
	name, _ := e.Value.(string)
	switch e.Op {
	case "native_cabi_v1":
		return m.callNative(e, args(0))
	case "literal":
		if n, ok := e.Value.(json.Number); ok {
			return m.numericLiteral(n)
		}
		return e.Value
	case "name":
		return s.get(name)
	case "guard":
		return m.guard(arg(0), e.Type)
	case "builtin_from_json", "builtin_from_json_preview":
		input := arg(0).(string)
		if e.Op == "builtin_from_json_preview" && !jsonScalarEscapes(input) {
			fail("E_VALUE: Invalid JSON input: unpaired Unicode surrogate")
		}
		return m.decodeTypedJSON(input, name)
	case "bind", "let_expr":
		value := arg(0)
		local := m.localScope(s, 1)
		local.setSlot(0, name, value)
		body := a[1]
		// Successive let bindings can share the frame. Install each name
		// only after its value is computed, including repeated names.
		if m.work == nil {
			for i := 1; i < smallScopeSize && (body.Op == "bind" || body.Op == "let_expr"); i++ {
				key, _ := body.Value.(string)
				next := m.eval(body.Operands[0], local)
				local.setSlot(i, key, next)
				body = body.Operands[1]
			}
		}
		result := m.eval(body, local)
		m.releaseScope(local)
		return result
	case "conditional":
		if arg(0).(bool) {
			return arg(1)
		}
		return arg(2)
	case "and":
		return arg(0).(bool) && arg(1).(bool)
	case "or":
		return arg(0).(bool) || arg(1).(bool)
	case "not":
		return !arg(0).(bool)
	case "coalesce":
		v := arg(0)
		if v == nil {
			return arg(1)
		}
		return v
	case "neg":
		v := arg(0)
		if i, ok := v.(*big.Int); ok {
			return new(big.Int).Neg(i)
		}
		return -num(v)
	case "cmp":
		return compare(name, arg(0), arg(1))
	case "add", "sub", "mul", "div", "mod":
		if m.work == nil && e.Op == "add" && e.Type == "Text" && len(a) == 2 && a[0].Op == "add" {
			return m.concat(e, s)
		}
		v := m.binary(e.Op, arg(0), arg(1))
		if m.work != nil {
			if n, ok := v.(*big.Int); ok && n.BitLen() > 4096 {
				fail("E_LIMIT: scalar comparison integer budget")
			}
		}
		return v
	case "call":
		f := arg(0).(*stmt)
		if owner, body := m.integerLeaf(f, len(a)-1); owner != nil {
			// Evaluate all arguments left-to-right before checking any, as
			// the ordinary call does. Never reuse an earlier call's values.
			var passed [2]any
			for i := range f.Parameters {
				passed[i] = arg(i + 1)
			}
			for i, p := range f.Parameters {
				m.guard(passed[i], p.Type)
			}
			return owner.native.invoke(body, passed[:len(f.Parameters)])
		}
		if xs := m.storedByteName(a[len(a)-1], s); xs != nil {
			if owner, leaf := m.readOnlyByteLeaf(f, len(a)); owner != nil {
				// The seed may itself need the boxed snapshot. Retain the
				// immutable buffer across its evaluation for this call.
				raw := inlineNativeOctets(xs.raw)
				if len(a) == 2 {
					return owner.native.invoke(leaf.Expression, []any{raw})
				}
				seed := owner.guard(arg(1), "Int")
				return owner.native.invoke(leaf.Expression, []any{seed, raw})
			}
		}
		if owner, leaf := m.inlineNativeByteLeaf(f, a); owner != nil {
			// Evaluate the seed first, then consume input, then validate the
			// arguments, in the same order as the ordinary call.
			var seed any
			if len(a) == 3 {
				seed = arg(1)
			}
			// This ABI already accepts larger buffers than ordinary input reserves.
			hint, pipe := boundedInputCapacityHint(m.in, m.inputSource, maxNativeInput)
			raw, err := readProgramBytes(m.in, hint, pipe)
			if err != nil {
				fail("E_IO: %v", err)
			}
			if len(a) == 2 {
				return owner.native.invoke(leaf.Expression, []any{inlineNativeOctets(raw)})
			}
			seed = owner.guard(seed, "Int")
			return owner.native.invoke(leaf.Expression, []any{seed, inlineNativeOctets(raw)})
		}
		var passed [smallScopeSize]any
		if len(a)-1 <= len(passed) {
			for i := 1; i < len(a); i++ {
				passed[i-1] = arg(i)
			}
			return m.call(f, passed[:len(a)-1])
		}
		return m.call(f, args(1))
	case "list":
		if len(a) == 0 {
			return emptyListValue
		}
		if m.work == nil && len(a) <= 32 {
			if cached, ok := m.textLists[e]; ok {
				return cached
			}
			if len(m.textLists) < 64 {
				return m.textList(e, s)
			}
		}
		return args(0)
	case "dict":
		o := newObject()
		for i := 0; i < len(a); i += 2 {
			k := arg(i).(string)
			o.set(k, arg(i+1))
		}
		return o
	case "lookup", "field", "record_field":
		o := arg(0).(*object)
		if e.Op == "lookup" {
			name = arg(1).(string)
		}
		v, found := o.lookup(name)
		if !found && e.Op != "lookup" && !strings.HasPrefix(e.Type, "Option[") {
			fail("E_VALUE: missing field %q", name)
		}
		return v
	case "record", "record_make", "record_with":
		if plan := e.record; plan != nil {
			o := newTypedObject(plan.keys)
			cells := o.slots()
			for i := range cells {
				cells[i] = arg(i)
			}
			return o
		}
		o := newObject()
		keys := e.Value
		start := 0
		if e.Op == "record_make" {
			keys = e.Value.(map[string]any)["fields"]
		}
		if e.Op == "record_with" {
			o = arg(0).(*object).copy()
			start = 1
		}
		names := keys.([]any)
		require(len(names)+start == len(a), "record field count")
		for i, k := range names {
			o.set(k.(string), arg(start+i))
		}
		return o
	case "enum_make":
		d := e.Value.(map[string]any)
		o := newObject()
		o.set("__tag", d["variant"].(string))
		o.set("__args", args(0))
		return o
	case "match":
		scrut := arg(0).(*object)
		vtag, _ := scrut.lookup("__tag")
		vargs, _ := scrut.lookup("__args")
		tag := vtag.(string)
		payload := vargs.([]any)
		d := e.Value.(map[string]any)
		arms := d["arms"].([]any)
		for i, rawArm := range arms {
			arm := rawArm.([]any)
			if arm[0] == nil || arm[0] == tag {
				local := s.child()
				binders := arm[1].([]any)
				for j, b := range binders {
					local.values[b.(string)] = payload[j]
				}
				return m.eval(a[i+1], local)
			}
		}
		fail("E_MATCH: unhandled enum variant %s", tag)
	case "index":
		if m.work == nil && isTextSplit(a[0]) {
			text, sep := m.splitInput(a[0], s)
			return splitItem(text, sep, arg(1).(*big.Int))
		}
		if xs := m.packedName(a[0], s); xs != nil {
			if i := listIndex(arg(1).(*big.Int), xs.size()); i >= 0 {
				return big.NewInt(xs.at(i))
			}
			return nil
		}
		if xs := m.storedByteName(a[0], s); xs != nil {
			raw := xs.raw
			if i := listIndex(arg(1).(*big.Int), len(raw)); i >= 0 {
				return integer(int(raw[i]))
			}
			return nil
		}
		xs := mustList(arg(0))
		if m.work == nil && isLastIndex(a[0], a[1]) {
			if len(xs) == 0 {
				return nil
			}
			return xs[len(xs)-1]
		}
		if i := listIndex(arg(1).(*big.Int), len(xs)); i >= 0 {
			return xs[i]
		}
		return nil
	case "dict_key_contains_preview":
		needle, hay := arg(0), arg(1)
		key, ok := needle.(string)
		if !ok {
			return false
		}
		_, ok = hay.(*object).lookup(key)
		return ok
	case "contains":
		needle := arg(0)
		if m.work == nil && a[1].Op == "list" {
			if found, ok := containsTextLiteral(needle, a[1]); ok {
				return found
			}
		}
		hay := arg(1)
		if values, ok := listItems(hay); ok {
			for _, x := range values {
				if equal(needle, x) {
					return true
				}
			}
			return false
		}
		switch v := hay.(type) {
		case string:
			return strings.Contains(v, needle.(string))
		case *object:
			_, ok := v.lookup(needle.(string))
			return ok
		}
	case "core", "builtin":
		if m.work == nil && len(a) == 1 && (name == "sum" || name == "len") {
			if a[0].Op == "name" && a[0].Type == "List[Int]" {
				key, _ := a[0].Value.(string)
				if column, ok := s.raw(key).(*projectionTotals); ok {
					if name == "len" {
						return integer(column.count)
					}
					return &column.sum
				}
			} else if name == "sum" {
				if column := projectIntegers(a[0], s); column != nil {
					return &column.sum
				}
			}
		}
		if name == "len" && len(a) == 1 && m.work == nil {
			line := a[0]
			if isTextSplit(line) {
				text, sep := m.splitInput(line, s)
				return m.computedInteger(int64(strings.Count(text, sep)) + 1)
			}
			if xs := m.packedName(line, s); xs != nil {
				return integer(xs.size())
			}
			if xs := m.storedByteName(line, s); xs != nil {
				return integer(len(xs.raw))
			}
			if (line.Op == "core" || line.Op == "builtin") && line.Value == "read_line" && len(line.Operands) == 0 {
				return integer(countLineRunes(m.in))
			}
			spec, _ := line.Value.(map[string]any)
			if line.Op == "list_comp" || (line.Op == "each" && spec["shape"] == "list") {
				return m.visitEach(line, s, true, false)
			}
		}
		if name == "sum" && m.preview && m.work == nil && len(a) == 1 && e.Type == "Int" && a[0].Type == "List[Int]" {
			line := a[0]
			if xs := m.packedName(line, s); xs != nil && xs.fitsSum() {
				return big.NewInt(xs.total())
			}
			spec, _ := line.Value.(map[string]any)
			if line.Op == "list_comp" || (line.Op == "each" && spec["shape"] == "list") {
				return m.visitEach(line, s, false, true)
			}
		}
		if plan := e.delete; plan != nil && m.work == nil {
			return plan.apply(m.eval(plan.input, s).(string))
		}
		// Core words take at most three operands. Their argument storage
		// does not outlive the call; collection values still use args.
		var operands [3]any
		if len(a) <= len(operands) {
			for i := range a {
				operands[i] = arg(i)
			}
			return m.word(name, operands[:len(a)])
		}
		return m.word(name, args(0))
	case "each", "list_comp":
		return m.each(e, s)
	case "history_count":
		return m.history(e, s)
	case "summarize":
		return m.summarize(e, s)
	case "example":
		x, y := arg(0), arg(1)
		if len(a) == 2 {
			return equal(x, y)
		}
		d := arithmetic("sub", x, y)
		return compare("<=", m.word("abs", []any{d}), arg(2))
	}
	fail("E_BIR: cannot execute %s", e.Op)
	return nil
}
func (m *machine) each(e *expr, s *scope) any {
	return m.visitEach(e, s, false, false)
}

// A consuming reduction can skip the output slice, not the body. The
// exception is tallying the unchanged binder, which cannot fail.
func (m *machine) visitEach(e *expr, s *scope, countOnly, sumOnly bool) any {
	rest := e.Operands[1:]
	names := []any{e.Value}
	shape := "list"
	if e.Op == "each" {
		d := e.Value.(map[string]any)
		names = d["binders"].([]any)
		shape = d["shape"].(string)
	}
	var key, value, condition *expr
	if shape == "dict" {
		key, rest = rest[0], rest[1:]
	}
	value, rest = rest[0], rest[1:]
	if len(rest) > 0 {
		condition = rest[0]
	}
	var o *object
	if key != nil {
		o = newObject()
	}
	xs := []any{}
	count := 0
	var sum *big.Int
	var tail []any
	if sumOnly {
		sum = new(big.Int)
	}
	identity := countOnly && value.Op == "name" && value.Value == names[0]
	sourceExpr := e.Operands[0]
	if identity && len(names) == 1 && isTextSplit(sourceExpr) {
		if rule, ok := planTextSegmentGuard(condition, names[0].(string)); ok {
			return big.NewInt(m.countSplitSegments(sourceExpr, s, []textSegmentCount{rule})[0])
		}
	}
	var source any
	var streamedRange bool
	var rangeEnd int
	var splitText, splitSeparator string
	if (sumOnly || (m.work == nil && len(names) == 1)) && (sourceExpr.Op == "core" || sourceExpr.Op == "builtin") &&
		sourceExpr.Value == "range" && len(sourceExpr.Operands) == 1 {
		n := m.eval(sourceExpr.Operands[0], s).(*big.Int)
		rangeEnd = rangeLength(n)
		if sumOnly && rangeEnd > 1 && key == nil && condition == nil && len(names) == 1 {
			if result := m.repeatedIntegerSum(value, s, names[0].(string), rangeEnd); result != nil {
				return result
			}
		}
		streamedRange = true
	} else if m.work == nil && len(names) == 1 && isTextSplit(sourceExpr) {
		splitText, splitSeparator = m.splitInput(sourceExpr, s)
		if !sumOnly && key == nil && value.Op == "name" && value.Value == names[0] {
			if literal, equal, ok := splitComparison(condition, names[0].(string)); ok {
				return m.filterSplit(splitText, splitSeparator, literal, equal, countOnly)
			}
		}
	} else {
		source = m.eval(sourceExpr, s)
	}
	var predicate rowPredicate
	var field rowField
	if rows, list := listItems(source); list && len(rows) > 0 && m.work == nil && key == nil && len(names) == 1 {
		binder := names[0].(string)
		if condition != nil {
			// Cache the plan, never the rows. A plan's field slots are
			// mutable, so keep it on this machine, off the shared program.
			var planned bool
			if predicate, planned = m.rowFilters[e]; !planned {
				if m.rowFilters == nil {
					m.rowFilters = make(map[*expr]rowPredicate)
				}
				predicate = buildRowPredicate(condition, binder, 4)
				m.rowFilters[e] = predicate
			}
		}
		field = planRowField(value, binder)
	}
	local := m.localScope(s, len(names))
	defer m.releaseScope(local)
	visit := func(k, v any) {
		// Only a successful pure guard can skip evaluation. A mismatched
		// row takes the ordinary path, with the original scope and order.
		checked := condition == nil
		if predicate != nil {
			if pass, ok := predicate(k); ok {
				if !pass {
					return
				}
				checked = true
			}
		}
		var item any
		projected := false
		if checked && field.valid {
			item, projected = field.read(k)
		}
		if !projected {
			local.setSlot(0, names[0].(string), k)
			if len(names) == 2 {
				local.setSlot(1, names[1].(string), v)
			}
			if !checked && !m.eval(condition, local).(bool) {
				return
			}
			if key != nil {
				k := m.eval(key, local).(string)
				o.set(k, m.eval(value, local))
				return
			}
			if !identity {
				item = m.eval(value, local)
			}
		}
		if countOnly {
			count++
		} else if sumOnly {
			if i, ok := item.(*big.Int); ok && tail == nil {
				sum.Add(sum, i)
			} else {
				// Do not trust a serialized type annotation alone. Finish
				// evaluating every item before applying the ordinary sum
				// rules to a non-integer tail.
				tail = append(tail, item)
			}
		} else {
			xs = append(xs, item)
		}
	}
	if !sumOnly && !countOnly && key == nil && condition == nil {
		// Cap the reservation even when the caller supplied an enormous range.
		size := rangeEnd
		if list, ok := listItems(source); ok {
			size = len(list)
		}
		if splitSeparator != "" {
			size = strings.Count(splitText, splitSeparator) + 1
		}
		xs = make([]any, 0, min(size, 4096))
	}
	if splitSeparator != "" {
		for {
			head, tail, ok := strings.Cut(splitText, splitSeparator)
			visit(head, nil)
			if !ok {
				break
			}
			splitText = tail
		}
	} else if streamedRange {
		var integers typedJSONIntBlocks
		for i := 0; i < rangeEnd; i++ {
			visit(m.rangeInteger(i, &integers), nil)
		}
	} else if values, ok := listItems(source); ok {
		if m.preview && len(names) != 1 {
			fail("E_TYPE: a list gives one name per item")
		}
		for _, x := range values {
			visit(x, nil)
		}
	} else {
		switch v := source.(type) {
		case *object:
			for i, k := range v.keys {
				visit(k, v.value(i))
			}
		default:
			fail("E_TYPE: expected collection")
		}
	}
	if key != nil {
		return o
	}
	if countOnly {
		return m.computedInteger(int64(count))
	}
	if sumOnly {
		if tail == nil {
			return sum
		}
		return total(append([]any{sum}, tail...))
	}
	if len(xs) == 0 {
		return emptyListValue
	}
	return xs
}
func (m *machine) history(e *expr, s *scope) any {
	xs := mustList(m.eval(e.Operands[0], s))
	d := e.Value.(map[string]any)
	past, now := d["past"].(string), d["current"].(string)
	plan := d["plan"]
	if m.work == nil && d["mode"] == "earlier" && (plan == nil || plan == "prefix-search") {
		if n, ok := historyIdentityCount(xs, e.Operands[1], past, now); ok {
			return integer(n)
		}
	}
	local := s.child()
	n := 0
	// The checker emits these linear-time plans for an existential comparison
	// against an earlier item. Preserve its time bound on long histories.
	if plan == "prefix-min" || plan == "prefix-max" {
		predicate := e.Operands[1]
		if predicate.Op == "not" {
			predicate = predicate.Operands[0]
		}
		side := numericIndex(d["past_side"])
		var best any
		for _, x := range xs {
			local.values[past], local.values[now] = x, x
			if best != nil && compare(d["comparison"].(string), best, m.eval(predicate.Operands[1-side], local)) {
				n++
			}
			candidate := m.eval(predicate.Operands[side], local)
			if best == nil || (plan == "prefix-min" && order(candidate, best) < 0) || (plan == "prefix-max" && order(candidate, best) > 0) {
				best = candidate
			}
		}
		return integer(n)
	}
	for i, x := range xs {
		local.values[now] = x
		start := 0
		if d["mode"] == "adjacent" && i > 0 {
			start = i - 1
		}
		for _, y := range xs[start:i] {
			local.values[past] = y
			if m.eval(e.Operands[1], local).(bool) {
				n++
				break
			}
		}
	}
	return integer(n)
}
func numericIndex(x any) int {
	n, err := x.(json.Number).Int64()
	if err != nil {
		fail("E_BIR: invalid operand index")
	}
	return int(n)
}
func (m *machine) summarize(e *expr, s *scope) any {
	if m.work == nil {
		if xs := m.packedName(e.Operands[0], s); xs != nil {
			if reduced := xs.summary(e); reduced != nil {
				return reduced
			}
		}
		if result := m.summarizeTextSegments(e, s); result != nil {
			return result
		}
		if result := m.summarizeCompoundTextSegments(e, s); result != nil {
			return result
		}
		if result := m.summarizeInputOctets(e); result != nil {
			return result
		}
	}
	xs := mustList(m.eval(e.Operands[0], s))
	d := e.Value.(map[string]any)
	binder := d["binder"].(string)
	fields := d["fields"].([]any)
	out := newObject()
	accumulators := out.storage.(map[string]any)
	local := s.child()
	type reduction struct {
		key, op      string
		value, guard int
		empty        any
		count        int64
		predicate    rowPredicate
		field        rowField
		directInt    bool
		intSum       *big.Int
	}
	rows := make([]reduction, len(fields))
	uniqueKeys := true
	for i, field := range fields {
		f := field.([]any)
		r := reduction{key: f[0].(string), op: f[1].(string), value: -1, guard: -1, empty: f[4]}
		if n, ok := r.empty.(json.Number); ok {
			r.empty = number(n)
		}
		if f[2] != nil {
			r.value = numericIndex(f[2])
			// A bare bound name evaluates to the row itself. Keep metered
			// evaluation and avoid looking up a skipped operand prematurely.
			if m.work == nil && r.value >= 0 && r.value < len(e.Operands) {
				r.directInt = isIntBinder(e.Operands[r.value], binder)
				r.field = planRowField(e.Operands[r.value], binder)
			}
		}
		if f[3] != nil {
			r.guard = numericIndex(f[3])
			if m.work == nil {
				r.predicate = planRowPredicate(e.Operands[r.guard], binder)
			}
		}
		var initial any
		if r.op == "sum" || r.op == "count" {
			initial = integer(0)
			if r.op == "sum" {
				if strings.HasPrefix(e.Operands[r.value].Type, "Float") {
					initial = 0.0
				} else {
					r.intSum = initial.(*big.Int)
				}
			}
		}
		if _, exists := accumulators[r.key]; exists {
			// Old Comb with duplicate labels shares the same accumulator.
			uniqueKeys = false
		}
		out.set(r.key, initial)
		rows[i] = r
	}
	for _, x := range xs {
		// A completely planned row never needs a lexical binding. Install
		// it once at the first fallback, before any interpreted expression.
		bound := false
		for i := range rows {
			r := &rows[i]
			if r.guard >= 0 {
				var pass, planned bool
				if r.predicate != nil {
					pass, planned = r.predicate(x)
				}
				if !planned {
					if !bound {
						local.values[binder] = x
						bound = true
					}
					pass = m.eval(e.Operands[r.guard], local).(bool)
				}
				if !pass {
					continue
				}
			}
			if r.op == "count" {
				if uniqueKeys {
					// A count is bounded by the length of the input slice.
					r.count++
				} else {
					out.set(r.key, arithmetic("add", accumulators[r.key], integer(1)))
				}
				continue
			}
			v := x
			if !r.directInt {
				var projected bool
				if r.field.valid {
					v, projected = r.field.read(x)
				}
				if !projected {
					if !bound {
						local.values[binder] = x
						bound = true
					}
					v = m.eval(e.Operands[r.value], local)
				}
			}
			switch r.op {
			case "sum":
				if n, ok := v.(*big.Int); uniqueKeys && r.intSum != nil && ok && n != nil {
					// This zero was created for the summary, never taken from an input row.
					r.intSum.Add(r.intSum, n)
					continue
				}
				out.set(r.key, arithmetic("add", accumulators[r.key], v))
				r.intSum = nil
			case "min", "max":
				old := accumulators[r.key]
				if old == nil {
					out.set(r.key, v)
				} else {
					out.set(r.key, minmax(r.op, []any{old, v}))
				}
			default:
				fail("E_BIR: unknown reducer %q", r.op)
			}
		}
	}
	for _, r := range rows {
		if uniqueKeys && r.op == "count" {
			out.set(r.key, big.NewInt(r.count))
		} else if accumulators[r.key] == nil {
			out.set(r.key, r.empty)
		}
	}
	return out
}
