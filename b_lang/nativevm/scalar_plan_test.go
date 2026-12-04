package main

import (
	"encoding/json"
	"math/big"
	"math/rand"
	"strconv"
	"testing"
)

func planExpr(op string, value any, args ...*expr) *expr {
	return &expr{Op: op, Value: value, Operands: args}
}
func planNum(n int64) *expr { return planExpr("literal", json.Number(strconv.FormatInt(n, 10))) }

func TestScalarPlanMatchesInterpreter(t *testing.T) {
	// Includes both arms of conditionals and short-circuit Boolean operations.
	a, b, c := planExpr("name", "a"), planExpr("name", "b"), planExpr("name", "enabled")
	delta := planExpr("sub", nil, a, b)
	planCondition := planExpr("or", nil, planExpr("and", nil, c, planExpr("cmp", ">=", delta, planNum(7))),
		planExpr("cmp", "==", a, b))
	fn := &stmt{Type: "Text", Parameters: []field{{"a", "Int"}, {"b", "Int"}, {"enabled", "Bool"}},
		Expression: planExpr("conditional", nil, planCondition, planExpr("literal", "✓"), planExpr("literal", "none"))}
	p := compileScalar(fn)
	if p == nil {
		t.Fatal("expected a plan")
	}
	slow := &machine{global: (&scope{}).child(), guardParameters: true}
	fast := &machine{global: slow.global, guardParameters: true, scalarPlans: map[*stmt]*scalarPlan{fn: p}}
	rng := rand.New(rand.NewSource(2026))
	for i := 0; i < 2000; i++ {
		args := []any{big.NewInt(rng.Int63n(101) - 50), big.NewInt(rng.Int63n(101) - 50), i%2 == 0}
		got, ok := p.run(args)
		want := slow.call(fn, args)
		if !ok || got != want || fast.call(fn, args) != want {
			t.Fatalf("%v: %v, %v, want %v", args, got, ok, want)
		}
	}
}

func TestScalarPlanPreservesExactOverflowAndLazyBranches(t *testing.T) {
	fn := &stmt{Type: "Int", Parameters: []field{{"a", "Int"}, {"direct", "Bool"}},
		Expression: planExpr("conditional", nil, planExpr("name", "direct"), planNum(0),
			planExpr("add", nil, planExpr("name", "a"), planNum(10)))}
	p := compileScalar(fn)
	if p == nil {
		t.Fatal("expected a plan")
	}
	a := []any{big.NewInt(scalarLimit - 1), true}
	if result, ok := p.run(a); !ok || result.(*big.Int).Sign() != 0 {
		t.Fatal("unused branch was evaluated")
	}
	a[1] = false
	if _, ok := p.run(a); ok {
		t.Fatal("expected fallback on large intermediate")
	}
	fast := &machine{global: (&scope{}).child(), guardParameters: true, scalarPlans: map[*stmt]*scalarPlan{fn: p}}
	if got := fast.call(fn, a).(*big.Int); got.Cmp(big.NewInt(scalarLimit+9)) != 0 {
		t.Fatal(got)
	}
	a[0] = new(big.Int).Lsh(big.NewInt(1), 100)
	if _, ok := p.run(a); ok {
		t.Fatal("expected fallback on large input")
	}
	if got := fast.call(fn, a).(*big.Int); got.Cmp(new(big.Int).Add(a[0].(*big.Int), big.NewInt(10))) != 0 {
		t.Fatal(got)
	}
	a[0] = 42.0
	if _, ok := p.run(a); ok {
		t.Fatal("wrong dynamic argument type entered the plan")
	}
}

func TestScalarPlanRejectsUnguardedUnsupportedShapes(t *testing.T) {
	for _, body := range []*expr{
		planExpr("name", "global"),
		planExpr("call", nil, planExpr("name", "lookup")),
		planExpr("div", nil, planNum(10), planNum(0)),
		planExpr("add", nil, planExpr("literal", "a"), planExpr("literal", "b")),
	} {
		f := &stmt{Type: "Int", Expression: body}
		if compileScalar(f) != nil {
			t.Fatalf("unexpected plan for %s", body.Op)
		}
	}
	f := &stmt{Type: "Int", Expression: planExpr("add", nil, planNum(10), planNum(1)), Requires: planExpr("literal", false)}
	if compileScalar(f) != nil {
		t.Fatal("contracted function bypassed the interpreter")
	}
}

func FuzzScalarPlanMatchesInterpreter(f *testing.F) {
	for _, seed := range [][]byte{{1}, {3, 4, 0, 2, 1, 7}, {4, 8, 2, 12, 9, 3, 7, 5}} {
		f.Add(seed, int64(11), int64(-42), true)
	}
	f.Fuzz(func(t *testing.T, data []byte, a, b int64, flag bool) {
		take := func() byte {
			if len(data) == 0 {
				return 0
			}
			v := data[0]
			data = data[1:]
			return v
		}
		var n, cond func(int) *expr
		n = func(depth int) *expr {
			v := take()
			if depth == 0 {
				return planNum(int64(int8(v)))
			}
			switch v % 6 {
			case 0:
				return planExpr("name", "a")
			case 1:
				return planExpr("name", "b")
			case 2:
				return planExpr("add", nil, n(depth-1), n(depth-1))
			case 3:
				return planExpr("sub", nil, n(depth-1), n(depth-1))
			case 4:
				return planExpr("neg", nil, n(depth-1))
			default:
				return planExpr("conditional", nil, cond(depth-1), n(depth-1), n(depth-1))
			}
		}
		cond = func(depth int) *expr {
			v := take()
			if depth == 0 {
				return planExpr("name", "flag")
			}
			switch v % 4 {
			case 0:
				return planExpr("and", nil, cond(depth-1), cond(depth-1))
			case 1:
				return planExpr("or", nil, cond(depth-1), cond(depth-1))
			case 2:
				return planExpr("not", nil, cond(depth-1))
			default:
				return planExpr("cmp", []string{"==", "!=", "<", "<=", ">", ">="}[take()%6], n(depth-1), n(depth-1))
			}
		}
		fun := &stmt{Type: "Int", Parameters: []field{{"a", "Int"}, {"b", "Int"}, {"flag", "Bool"}},
			Expression: planExpr("add", nil, planNum(0), n(4))}
		p := compileScalar(fun)
		if p == nil {
			return
		}
		args := []any{big.NewInt(a), big.NewInt(b), flag}
		slow := &machine{global: (&scope{}).child(), guardParameters: true}
		want := slow.call(fun, args).(*big.Int)
		fast := &machine{global: slow.global, guardParameters: true, scalarPlans: map[*stmt]*scalarPlan{fun: p}}
		if got := fast.call(fun, args).(*big.Int); got.Cmp(want) != 0 {
			t.Fatalf("%v: got %v, want %v", args, got, want)
		}
	})
}

func TestScalarPlanIsLazyAndSkipsMeteredCalls(t *testing.T) {
	fn := stmt{Name: "inc", Op: "fn", Type: "Int", Parameters: []field{{"a", "Int"}},
		Expression: planExpr("add", nil, planExpr("name", "a"), planNum(1))}
	p := &program{Version: 2, Statements: []stmt{fn}}
	m := instantiate(p, nil, nil)
	if len(m.scalarPlans) != 0 {
		t.Fatal("uncalled function was compiled")
	}
	f := m.global.get("inc").(*stmt)
	if got := m.call(f, []any{big.NewInt(41)}).(*big.Int); got.Int64() != 42 || m.scalarPlans[f] == nil {
		t.Fatal("scalar function was not planned and run")
	}
	remaining := 1
	m.work = &remaining
	defer func() {
		if v := recover(); v != (fault{"E_LIMIT: scalar comparison work budget"}) {
			t.Fatalf("metered call ignored the work budget: %v", v)
		}
	}()
	m.call(f, []any{big.NewInt(41)})
}
