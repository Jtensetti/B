package main

import (
	"math"
	"math/big"
	"strings"
)

func numeric(v any) bool {
	switch v.(type) {
	case *big.Int, float64:
		return true
	}
	return false
}

// B's dynamic Any boundary can contain Booleans in a numeric comparison.
func comparableScalar(v any) any {
	if x, ok := v.(bool); ok {
		if x {
			return integer(1)
		}
		return integer(0)
	}
	return v
}
func order(a, b any) int {
	if x, ok := a.(string); ok {
		if y, ok := b.(string); ok {
			return strings.Compare(x, y)
		}
		fail("E_TYPE: Text and a non-Text value cannot be ordered")
	}
	a, b = comparableScalar(a), comparableScalar(b)
	if !numeric(a) || !numeric(b) {
		fail("E_TYPE: values cannot be ordered")
	}
	if i, ok := a.(*big.Int); ok {
		if j, ok := b.(*big.Int); ok {
			return i.Cmp(j)
		}
		f := b.(float64)
		if math.IsInf(f, 1) {
			return -1
		}
		if math.IsInf(f, -1) {
			return 1
		}
		return new(big.Float).SetInt(i).Cmp(new(big.Float).SetFloat64(f))
	}
	if _, ok := b.(*big.Int); ok {
		return -order(b, a)
	}
	x, y := a.(float64), b.(float64)
	if x < y {
		return -1
	}
	if x > y {
		return 1
	}
	return 0
}
func equal(a, b any) bool {
	if a == nil || b == nil {
		return a == nil && b == nil
	}
	a, b = comparableScalar(a), comparableScalar(b)
	if numeric(a) && numeric(b) {
		if f, ok := a.(float64); ok && math.IsNaN(f) {
			return false
		}
		if f, ok := b.(float64); ok && math.IsNaN(f) {
			return false
		}
		return order(a, b) == 0
	}
	if x, ok := listItems(a); ok {
		y, ok := listItems(b)
		if !ok || len(x) != len(y) {
			return false
		}
		for i, v := range x {
			if !equal(v, y[i]) {
				return false
			}
		}
		return true
	}
	switch x := a.(type) {
	case string:
		y, ok := b.(string)
		return ok && x == y
	case *object:
		y, ok := b.(*object)
		if !ok || len(x.keys) != len(y.keys) {
			return false
		}
		for i, k := range x.keys {
			v, ok := y.lookup(k)
			if !ok || !equal(x.value(i), v) {
				return false
			}
		}
		return true
	}
	return false
}
func compare(op string, a, b any) bool {
	switch op {
	case "==":
		return equal(a, b)
	case "!=":
		return !equal(a, b)
	}
	if xs, ok := listItems(a); ok {
		ys, ok := listItems(b)
		if !ok {
			fail("E_TYPE: a list can only be ordered against another list")
		}
		for i := 0; i < len(xs) && i < len(ys); i++ {
			if !equal(xs[i], ys[i]) {
				return compare(op, xs[i], ys[i])
			}
		}
		return compare(op, integer(len(xs)), integer(len(ys)))
	}
	if f, ok := a.(float64); ok && math.IsNaN(f) {
		return false
	}
	if f, ok := b.(float64); ok && math.IsNaN(f) {
		return false
	}
	n := order(a, b)
	switch op {
	case "<":
		return n < 0
	case "<=":
		return n <= 0
	case ">":
		return n > 0
	case ">=":
		return n >= 0
	}
	fail("E_BIR: unknown comparison %q", op)
	return false
}
func arithmetic(op string, a, b any) any {
	if op == "add" {
		if x, ok := a.(string); ok {
			return x + b.(string)
		}
		if x, ok := listItems(a); ok {
			return append(append([]any{}, x...), mustList(b)...)
		}
	}
	if i, ok := a.(*big.Int); ok {
		if j, ok := b.(*big.Int); ok {
			z := new(big.Int)
			switch op {
			case "add":
				return z.Add(i, j)
			case "sub":
				return z.Sub(i, j)
			case "mul":
				return z.Mul(i, j)
			}
			if j.Sign() == 0 {
				fail("E_DIV_ZERO: division by zero")
			}
			if op == "div" {
				f, _ := new(big.Rat).SetFrac(i, j).Float64()
				if math.IsInf(f, 0) {
					fail("E_VALUE: division outside Float range")
				}
				if i.Sign() == 0 && j.Sign() < 0 {
					return math.Copysign(0, -1)
				}
				return f
			}
			r := z.Rem(i, j)
			if r.Sign() != 0 && r.Sign() != j.Sign() {
				r.Add(r, j)
			}
			return r
		}
	}
	x, y := num(a), num(b)
	switch op {
	case "add":
		return x + y
	case "sub":
		return x - y
	case "mul":
		return x * y
	}
	if y == 0 {
		fail("E_DIV_ZERO: division by zero")
	}
	if op == "div" {
		return x / y
	}
	r := math.Mod(x, y)
	if r == 0 {
		return math.Copysign(0, y)
	}
	if math.Signbit(r) != math.Signbit(y) {
		r += y
	}
	return r
}
func nearest(r *big.Rat) *big.Int {
	q, rem := new(big.Int), new(big.Int)
	q.QuoRem(r.Num(), r.Denom(), rem)
	twice := new(big.Int).Lsh(new(big.Int).Abs(rem), 1)
	c := twice.Cmp(r.Denom())
	if c > 0 || (c == 0 && q.Bit(0) != 0) {
		q.Add(q, big.NewInt(int64(r.Sign())))
	}
	return q
}
func roundPlaces(v any, places *big.Int) any {
	i, isInt := v.(*big.Int)
	if isInt && places.Sign() >= 0 {
		return i
	}
	if !isInt && (math.IsInf(num(v), 0) || math.IsNaN(num(v))) {
		return v
	}
	limit := 350
	if isInt {
		limit = len(i.Text(10)) + 1
	}
	bound := integer(limit)
	if places.Cmp(bound) > 0 {
		return v
	}
	if places.Cmp(new(big.Int).Neg(bound)) < 0 {
		if isInt {
			return integer(0)
		}
		return math.Copysign(0, num(v))
	}
	n := places.Int64()
	power := new(big.Int).Exp(integer(10), new(big.Int).Abs(places), nil)
	scale := new(big.Rat).SetInt(power)
	r := new(big.Rat)
	if isInt {
		r.SetInt(i)
	} else {
		r.SetFloat64(num(v))
	}
	if n < 0 {
		r.Quo(r, scale)
	} else {
		r.Mul(r, scale)
	}
	q := nearest(r)
	if isInt {
		return q.Mul(q, power)
	}
	r.SetInt(q)
	if n < 0 {
		r.Mul(r, scale)
	} else {
		r.Quo(r, scale)
	}
	f, _ := r.Float64()
	if f == 0 {
		return math.Copysign(0, num(v))
	}
	if math.IsInf(f, 0) {
		fail("E_VALUE: rounded Float outside range")
	}
	return f
}

// Keep integer totals exact. The Float path retains small terms across
// cancellation, following the compensated summation of the reference host.
func total(values []any) any {
	n := new(big.Int)
	var hi, lo float64
	floats := false
	for _, value := range values {
		if !floats {
			if i, ok := value.(*big.Int); ok {
				n.Add(n, i)
				continue
			}
			floats, hi = true, num(n)
		}
		x := num(value)
		next := hi + x
		if math.Abs(hi) >= math.Abs(x) {
			lo += (hi - next) + x
		} else {
			lo += (x - next) + hi
		}
		hi = next
	}
	if !floats {
		return n
	}
	if lo != 0 && !math.IsInf(lo, 0) && !math.IsNaN(lo) {
		return hi + lo
	}
	return hi
}
