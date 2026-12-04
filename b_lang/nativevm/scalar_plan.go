package main

import (
	"encoding/json"
	"math/big"
)

// The standalone engine can lower a restricted, effect-free function body to
// this private instruction stream. Existing Comb files never contain it.
type scalarKind uint8

const (
	scalarInvalid scalarKind = iota
	scalarInt
	scalarBool
	scalarText
)

type planValue struct {
	n int64
	s string
}
type scalarOp uint8

const (
	loadScalar scalarOp = iota
	loadArg
	addScalar
	subScalar
	negateScalar
	notScalar
	eqInt
	neqInt
	eqText
	neqText
	ltInt
	leInt
	gtInt
	geInt
	jumpIfFalse
	jumpScalar
)

type scalarInstruction struct {
	op          scalarOp
	index       int
	val         planValue
	textLiteral bool
}
type scalarPlan struct {
	params []scalarKind
	result scalarKind
	code   []scalarInstruction
}

func planKindFor(typ string) scalarKind {
	switch typ {
	case "Int":
		return scalarInt
	case "Bool":
		return scalarBool
	case "Text":
		return scalarText
	default:
		return scalarInvalid
	}
}

const scalarLimit = int64(1) << 62

func smallScalar(n int64) bool { return n >= -scalarLimit && n < scalarLimit }
func scalarTruth(v bool) planValue {
	if v {
		return planValue{n: 1}
	}
	return planValue{}
}

func compileScalar(f *stmt) *scalarPlan {
	if f.Expression == nil || f.Requires != nil || f.Ensures != nil || len(f.Parameters) > 8 {
		return nil
	}
	p := &scalarPlan{result: planKindFor(f.Type)}
	if p.result == scalarInvalid {
		return nil
	}
	params := map[string]int{}
	for i, parameter := range f.Parameters {
		kind := planKindFor(parameter.Type)
		if _, repeated := params[parameter.Name]; repeated || kind == scalarInvalid {
			return nil
		}
		params[parameter.Name] = i
		p.params = append(p.params, kind)
	}
	if p.emit(f.Expression, params, 0) != p.result || len(p.code) <= 1 {
		return nil
	}
	return p
}

func (p *scalarPlan) emit(e *expr, params map[string]int, depth int) scalarKind {
	if e == nil || depth >= 18 || len(p.code) >= 128 {
		return scalarInvalid
	}
	a := e.Operands
	child := func(i int) scalarKind { return p.emit(a[i], params, depth+1) }
	appendOp := func(op scalarOp) { p.code = append(p.code, scalarInstruction{op: op}) }
	switch e.Op {
	case "name":
		name, ok := e.Value.(string)
		i, found := params[name]
		if len(a) != 0 || !ok || !found {
			return scalarInvalid
		}
		p.code = append(p.code, scalarInstruction{op: loadArg, index: i})
		return p.params[i]
	case "literal":
		if len(a) != 0 {
			return scalarInvalid
		}
		inst := scalarInstruction{op: loadScalar}
		var kind scalarKind
		switch v := e.Value.(type) {
		case bool:
			inst.val, kind = scalarTruth(v), scalarBool
		case string:
			inst.val, kind = planValue{s: v}, scalarText
			inst.textLiteral = true
		case json.Number:
			n, err := v.Int64()
			if err != nil || !smallScalar(n) {
				return scalarInvalid
			}
			inst.val, kind = planValue{n: n}, scalarInt
		default:
			return scalarInvalid
		}
		p.code = append(p.code, inst)
		return kind
	case "guard", "neg", "not":
		if len(a) != 1 {
			return scalarInvalid
		}
		kind := child(0)
		switch {
		case e.Op == "guard" && planKindFor(e.Type) == kind:
			return kind
		case e.Op == "neg" && kind == scalarInt:
			appendOp(negateScalar)
			return kind
		case e.Op == "not" && kind == scalarBool:
			appendOp(notScalar)
			return kind
		}
	case "add", "sub":
		if len(a) != 2 || child(0) != scalarInt || child(1) != scalarInt {
			return scalarInvalid
		}
		if e.Op == "add" {
			appendOp(addScalar)
		} else {
			appendOp(subScalar)
		}
		return scalarInt
	case "cmp":
		if len(a) != 2 {
			return scalarInvalid
		}
		left, right := child(0), child(1)
		if left == scalarInvalid || left != right {
			return scalarInvalid
		}
		op, _ := e.Value.(string)
		switch op {
		case "==":
			if left == scalarText {
				appendOp(eqText)
			} else {
				appendOp(eqInt)
			}
		case "!=":
			if left == scalarText {
				appendOp(neqText)
			} else {
				appendOp(neqInt)
			}
		case "<", "<=", ">", ">=":
			if left != scalarInt {
				return scalarInvalid
			}
			switch op {
			case "<":
				appendOp(ltInt)
			case "<=":
				appendOp(leInt)
			case ">":
				appendOp(gtInt)
			case ">=":
				appendOp(geInt)
			}
		default:
			return scalarInvalid
		}
		return scalarBool
	case "conditional", "and", "or":
		if (e.Op == "conditional" && len(a) != 3) || (e.Op != "conditional" && len(a) != 2) || child(0) != scalarBool {
			return scalarInvalid
		}
		start := len(p.code)
		appendOp(jumpIfFalse)
		var yes, no scalarKind
		if e.Op == "or" {
			p.code = append(p.code, scalarInstruction{op: loadScalar, val: scalarTruth(true)})
			yes = scalarBool
		} else {
			yes = child(1)
		}
		end := len(p.code)
		appendOp(jumpScalar)
		p.code[start].index = len(p.code)
		switch e.Op {
		case "conditional":
			no = child(2)
		case "and":
			appendOp(loadScalar)
			no = scalarBool
		case "or":
			no = child(1)
		}
		p.code[end].index = len(p.code)
		if yes == no && (e.Op == "conditional" || yes == scalarBool) {
			return yes
		}
	}
	return scalarInvalid
}

func (p *scalarPlan) run(args []any) (any, bool) {
	var inputs [8]planValue
	for i, kind := range p.params {
		var ok bool
		switch kind {
		case scalarInt:
			v, valid := args[i].(*big.Int)
			if !valid || v == nil || !v.IsInt64() || !smallScalar(v.Int64()) {
				return nil, false
			}
			inputs[i].n = v.Int64()
		case scalarBool:
			v, valid := args[i].(bool)
			if !valid {
				return nil, false
			}
			inputs[i] = scalarTruth(v)
		case scalarText:
			inputs[i].s, ok = args[i].(string)
			if !ok {
				return nil, false
			}
		}
	}
	// A binary node keeps at most one left result on the stack while
	// entering its right child. The compile-time depth cap bounds this stack.
	var stack [18]planValue
	top := 0
	for pc := 0; pc < len(p.code); pc++ {
		ins := p.code[pc]
		switch ins.op {
		case loadScalar:
			stack[top] = ins.val
			top++
		case loadArg:
			stack[top] = inputs[ins.index]
			top++
		case jumpIfFalse:
			top--
			if stack[top].n == 0 {
				pc = ins.index - 1
			}
		case jumpScalar:
			pc = ins.index - 1
		case notScalar:
			stack[top-1].n = 1 - stack[top-1].n
		case negateScalar:
			n := -stack[top-1].n
			if !smallScalar(n) {
				return nil, false
			}
			stack[top-1].n = n
		default:
			b, a := stack[top-1], stack[top-2]
			top--
			var v planValue
			switch ins.op {
			case addScalar, subScalar:
				// Bounded operands make both operations safe in signed int64.
				n := a.n + b.n
				if ins.op == subScalar {
					n = a.n - b.n
				}
				if !smallScalar(n) {
					return nil, false
				}
				v.n = n
			case eqInt:
				v = scalarTruth(a.n == b.n)
			case neqInt:
				v = scalarTruth(a.n != b.n)
			case eqText:
				v = scalarTruth(a.s == b.s)
			case neqText:
				v = scalarTruth(a.s != b.s)
			case ltInt:
				v = scalarTruth(a.n < b.n)
			case leInt:
				v = scalarTruth(a.n <= b.n)
			case gtInt:
				v = scalarTruth(a.n > b.n)
			case geInt:
				v = scalarTruth(a.n >= b.n)
			}
			stack[top-1] = v
		}
	}
	switch p.result {
	case scalarInt:
		return big.NewInt(stack[0].n), true
	case scalarBool:
		return stack[0].n != 0, true
	case scalarText:
		return stack[0].s, true
	}
	return nil, false
}
