package main

import (
	"bufio"
	"encoding/json"
	"io"
	"math/big"
	"math/rand"
	"strings"
	"testing"
)

// A zero-edged maximum alignment recurrence. The second projection looks
// forward, so the final missing item must be replaced with an empty list.
const alignmentSource = `
fn emit(prior: List[Int], token: Int, values: List[Int], pos: Int, carry: Int) -> List[Int] pure =
    if pos > tally(values) then []
    else let reward = if (values[pos - 1] ?? 0) != token then 0 else 1 in
    let best = pick_high(carry, pick_high(reward + (prior[pos - 1] ?? 0), prior[pos] ?? 0)) in
    [best] + emit(prior, token, values, pos + 1, best)
fn advance(xs: List[Int], ys: List[Int], i: Int, prev: List[Int]) -> Int pure =
    if i > tally(xs) then prev[tally(ys)] ?? 0
    else advance(xs, ys, i + 1, [0] + emit(prev, xs[i - 1] ?? 0, ys, 1, 0))
fn score(xs: List[Int], ys: List[Int]) -> Int pure =
    advance(xs, ys, 1, [0 for k in steps(tally(ys) + 1)])
fn pairs(data: List[List[Int]]) -> Int pure =
    total([score(data[k] ?? [], data[k + 1] ?? []) for k in steps(tally(data))])
`

func rowFixture(source string) *machine {
	p, links := compileSource("rows.bee", source, "0.39-preview", nil)
	attach(p, nil, links)
	encoded, err := json.Marshal(p)
	if err != nil {
		panic(err)
	}
	return instantiate(loadProgram(encoded), bufio.NewReader(strings.NewReader("")), io.Discard)
}

func rowValue(nums ...int) []any {
	values := make([]any, len(nums))
	for i, n := range nums {
		values[i] = integer(n)
	}
	return values
}

func TestScanMatchesMeteredCalls(t *testing.T) {
	rng := rand.New(rand.NewSource(67591))
	for _, tc := range []struct {
		name, expr string
		vector     bool
	}{
		{"subsequence", "pick_high(carry, pick_high(reward + (prior[pos - 1] ?? 0), prior[pos] ?? 0))", true},
		{"signed reset", "pick_high(0, pick_high(carry - 2, pick_high((prior[pos] ?? 0) - 3, (prior[pos - 1] ?? 0) + reward - 1)))", false},
		{"single predecessor", "(prior[pos - 1] ?? 0) + reward", false},
		{"shift and duplicate", "pick_low(carry + 2, pick_low(carry + 4, prior[pos] ?? 0)) - 1", false},
		{"different branches", "if token == (values[pos - 1] ?? 0) then (prior[pos - 1] ?? 0) + 1 else pick_high(carry, prior[pos] ?? 0)", false},
	} {
		t.Run(tc.name, func(t *testing.T) {
			start, end := strings.Index(alignmentSource, "pick_high"), strings.Index(alignmentSource, " in\n    [best]")
			m := rowFixture(alignmentSource[:start] + tc.expr + alignmentSource[end:])
			f := m.global.get("pairs").(*stmt)
			driver := m.global.get("score").(*stmt)
			for round := 0; round < 10; round++ {
				input := make([]any, 35)
				for i := range input {
					n := rng.Intn(7)
					if i < 20 {
						n = 5
					}
					list := make([]any, n)
					for j := range list {
						list[j] = integer(rng.Intn(4))
					}
					input[i] = list
				}
				if round == 9 {
					input[7] = rowValue(0, -1, 256)
				}
				args := []any{input}
				got := m.call(f, args)
				b := m.batch
				if b == nil || &b.input[0] != &input[0] || (len(b.groups) != 0) != (tc.vector && round != 9) {
					t.Fatal("wrong execution plan")
				}
				for i := range b.work {
					b.work[i] = -1234567
				}
				for i := range b.vectors {
					for k := range b.vectors[i] {
						b.vectors[i][k] = 211
					}
				}
				if !equal(got, m.call(f, args)) || b != m.batch {
					t.Fatal("scratch state escaped a call")
				}
				direct := m.call(driver, input[:2])
				if m.scan == nil {
					t.Fatal("missing scalar scan")
				}
				work := 1_000_000
				m.work = &work
				want := m.call(f, args)
				if work >= 999_900 || !equal(want, got) || !equal(direct, m.call(driver, input[:2])) {
					t.Fatalf("round %d: optimized %v, ordinary %v, budget left %d", round, got, want, work)
				}
				m.work = nil
			}
		})
	}
}

func TestScanRejections(t *testing.T) {
	for _, change := range []struct{ from, to string }{
		{"[best] + emit", "[carry] + emit"},
		{"pos + 1, best", "pos + 2, best"},
		{"[0] + emit", "[i] + emit"},
		{"pos > tally(values)", "pos >= tally(values)"},
		{"prior[pos - 1]", "prior[pos - 2]"},
		{"advance(xs, ys, 1,", "advance(xs, ys, 0,"},
		{"then 0 else 1", "then 0 else 18446744073709551617"},
		{"let best =", "let ignored = 1 / token in let best ="},
		{"List[Int] pure =", "List[Int] pure requires pos > 0 ="},
		{"prev: List[Int]) -> Int pure =", "prev: List[Int]) -> Int pure ensures result >= 0 ="},
	} {
		m := rowFixture(strings.Replace(alignmentSource, change.from, change.to, 1))
		if m.compileRowScan(m.global.get("score").(*stmt)) != nil {
			t.Errorf("accepted %q", change.to)
		}
	}
	m := rowFixture(alignmentSource)
	driver := m.global.get("score").(*stmt)
	f := m.global.get("pairs").(*stmt)
	for _, bad := range []any{nil, []any{false}, []any{(*big.Int)(nil)}, []any{new(big.Int).Lsh(integer(1), 100)}, make([]any, maxRowAxis+1)} {
		if m.rowCall(driver, []any{rowValue(1), bad}) != nil || m.rowCall(f, []any{[]any{rowValue(1), bad}}) != nil {
			t.Fatal("accepted noncanonical or wide input")
		}
	}
	m.links["advance"] = boundFunction{m, driver}
	if m.compileRowScan(driver) != nil {
		t.Fatal("followed a module link")
	}
	delete(m.links, "advance")
	cell := m.global.get("emit").(*stmt)
	cell.Parameters[1].Name = cell.Parameters[0].Name
	if m.compileRowScan(driver) != nil {
		t.Fatal("duplicate parameter in BIR")
	}
}

func TestScanBindingAndEdition(t *testing.T) {
	m := rowFixture(alignmentSource)
	f := m.global.get("pairs").(*stmt)
	args := []any{[]any{rowValue(2, 1), rowValue(2, 1), rowValue(1)}}
	for _, flags := range [][2]bool{{false, true}, {true, false}} {
		m.preview, m.guardParameters = flags[0], flags[1]
		if !equal(m.call(f, args), integer(3)) || m.batch != nil || m.scan != nil {
			t.Fatal("unexpected legacy optimization")
		}
	}
	m.preview, m.guardParameters = true, true
	if !equal(m.call(f, args), integer(3)) || m.batch == nil {
		t.Fatal("expected a batch")
	}
	// Later module-level declarations can replace dependencies in loaded BIR.
	other := rowFixture(strings.Replace(alignmentSource, "then 0 else 1", "then 0 else 2", 1))
	m.global.values["emit"] = other.global.get("emit")
	if !equal(m.call(f, args), integer(6)) {
		t.Fatal("stale cell declaration")
	}
}

func TestScanWidthAndProjection(t *testing.T) {
	m := rowFixture(strings.Replace(alignmentSource, "data[k + 1]", "data[k - 1]", 1))
	f := m.global.get("pairs").(*stmt)
	input := []any{rowValue(2, 2), rowValue(2), rowValue(1, 2)}
	// k=0 must select the last entry for k-1.
	if !equal(m.call(f, []any{input}), integer(3)) || m.batch == nil {
		t.Fatal("negative projection did not wrap")
	}
	x := make([]any, 254)
	for i := range x {
		x[i] = integer(1)
	}
	if !equal(m.call(f, []any{[]any{x, rowValue(1), append(x, integer(1))}}), integer(256)) ||
		len(m.batch.pairs) != 2 || len(m.batch.groups) != 1 {
		t.Fatal("incorrect 255/256 boundary")
	}
}

func TestScanBatchBoundaries(t *testing.T) {
	input := []any{rowValue(1), rowValue(2)}
	for _, change := range []struct{ from, to string }{
		{"data[k + 1] ?? []", "data[k + 1] ?? [3]"},
		{"data[k + 1]", "data[k * 2]"},
		{"steps(tally(data))", "steps(tally(data) + 1)"},
		{"steps(tally(data))]", "steps(tally(data)) where k > 0]"},
		{"data: List[List[Int]]) -> Int pure =", "data: List[List[Int]]) -> Int pure ensures result >= 0 ="},
	} {
		m := rowFixture(strings.Replace(alignmentSource, change.from, change.to, 1))
		if m.compileRowBatch(m.global.get("pairs").(*stmt), input) != nil {
			t.Errorf("accepted projection %q", change.to)
		}
	}

	// A misleading annotation cannot make an effectful operation disappear.
	m := rowFixture(alignmentSource)
	emit := m.global.get("emit").(*stmt)
	body := rowUnguard(emit.Expression, "List[Int]").Operands[2]
	body.Operands[0] = &expr{Op: "core", Value: "read_line", Type: "Int"}
	if m.compileRowScan(m.global.get("score").(*stmt)) != nil {
		t.Fatal("skipped read")
	}
}
