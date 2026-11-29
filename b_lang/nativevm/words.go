package main

import (
	"io"
	"math"
	"math/big"
	"sort"
	"strings"
	"unicode/utf8"
)

type arity struct{ min, max int }

var wordArity = func() map[string]arity {
	table := map[string]arity{}
	for shape, names := range map[arity]string{
		{0, 0}: "stdin_text read_line",
		{1, 1}: "len abs round_even round_away scalar to_text to_float to_int json_encode sorted keys values text range ceil floor upper lower trim sum to_json min_of max_of str_lower str_upper str_trim",
		{2, 2}: "min max div_euclid rem_euclid rem_trunc str_contains str_starts str_ends str_split str_join join",
		{3, 3}: "str_replace", {1, 2}: "round",
	} {
		for _, name := range strings.Fields(names) {
			table[name] = shape
		}
	}
	return table
}()

func minmax(op string, values []any) any {
	if len(values) == 0 {
		return nil
	}
	best := values[0]
	for _, v := range values[1:] {
		if (op == "min" && compare("<", v, best)) || (op == "max" && compare(">", v, best)) {
			best = v
		}
	}
	return best
}
func (m *machine) word(name string, args []any) any {
	if name == "stdin_text" {
		raw, err := io.ReadAll(m.in)
		if err != nil {
			fail("E_IO: %v", err)
		}
		return string(raw)
	}
	if name == "read_line" {
		s, err := m.in.ReadString('\n')
		if err != nil && err != io.EOF {
			fail("E_IO: %v", err)
		}
		return strings.TrimRight(s, "\r\n")
	}
	v := args[0]
	switch name {
	case "len":
		switch x := v.(type) {
		case string:
			return integer(utf8.RuneCountInString(x))
		case []any:
			return integer(len(x))
		case *object:
			return integer(len(x.keys))
		}
	case "scalar":
		return v
	case "abs":
		if n, ok := v.(*big.Int); ok {
			return new(big.Int).Abs(n)
		}
		return math.Abs(num(v))
	case "min", "max":
		return minmax(name, args)
	case "min_of", "max_of":
		return minmax(strings.TrimSuffix(name, "_of"), v.([]any))
	case "round_even":
		return exactInt(math.RoundToEven(num(v)))
	case "round_away":
		f := num(v)
		if f >= 0 {
			return exactInt(math.Floor(f + 0.5))
		}
		return exactInt(math.Ceil(f - 0.5))
	case "round":
		if len(args) > 1 {
			return roundPlaces(v, args[1].(*big.Int))
		}
		if i, ok := v.(*big.Int); ok {
			return i
		}
		return exactInt(math.RoundToEven(num(v)))
	case "div_euclid", "rem_euclid", "rem_trunc":
		a, b := v.(*big.Int), args[1].(*big.Int)
		if b.Sign() == 0 {
			fail("E_DIV_ZERO: division by zero")
		}
		switch name {
		case "div_euclid":
			return new(big.Int).Div(a, b)
		case "rem_euclid":
			return new(big.Int).Mod(a, b)
		default:
			return new(big.Int).Rem(a, b)
		}
	case "ceil", "floor":
		if i, ok := v.(*big.Int); ok {
			return i
		}
		if name == "ceil" {
			return exactInt(math.Ceil(num(v)))
		}
		return exactInt(math.Floor(num(v)))
	case "to_int":
		if i, ok := v.(*big.Int); ok {
			return i
		}
		if s, ok := v.(string); ok {
			n, good := new(big.Int).SetString(strings.TrimSpace(s), 10)
			if !good {
				fail("E_VALUE: invalid Int")
			}
			return n
		}
		return exactInt(num(v))
	case "to_float":
		f := num(v)
		if math.IsNaN(f) || math.IsInf(f, 0) {
			fail("E_VALUE: nonfinite Float")
		}
		return f
	case "text", "to_text":
		if x, ok := v.(bool); ok {
			if x {
				return "true"
			}
			return "false"
		}
		if v == nil && name == "to_text" {
			return "none"
		}
		return render(v, "print")
	case "to_json":
		return render(v, "json")
	case "json_encode":
		return render(v, "compact")
	case "str_contains":
		return strings.Contains(v.(string), args[1].(string))
	case "str_starts":
		return strings.HasPrefix(v.(string), args[1].(string))
	case "str_ends":
		return strings.HasSuffix(v.(string), args[1].(string))
	case "lower", "str_lower":
		return bCase(v.(string), false)
	case "upper", "str_upper":
		return bCase(v.(string), true)
	case "trim", "str_trim":
		return strings.TrimFunc(v.(string), bWhitespace)
	case "str_split":
		sep := args[1].(string)
		if sep == "" {
			fail("E_VALUE: empty separator")
		}
		parts := strings.Split(v.(string), sep)
		out := make([]any, len(parts))
		for i, s := range parts {
			out[i] = s
		}
		return out
	case "str_join", "join":
		xs := v.([]any)
		parts := make([]string, len(xs))
		for i, x := range xs {
			parts[i] = x.(string)
		}
		return strings.Join(parts, args[1].(string))
	case "str_replace":
		return strings.ReplaceAll(v.(string), args[1].(string), args[2].(string))
	case "sorted":
		xs := append([]any{}, v.([]any)...)
		sort.SliceStable(xs, func(i, j int) bool { return compare("<", xs[i], xs[j]) })
		return xs
	case "keys", "values":
		o := v.(*object)
		out := make([]any, len(o.keys))
		for i, k := range o.keys {
			if name == "keys" {
				out[i] = k
			} else {
				out[i] = o.data[k]
			}
		}
		return out
	case "sum":
		var sum any = integer(0)
		for _, x := range v.([]any) {
			sum = arithmetic("add", sum, x)
		}
		return sum
	case "range":
		n := v.(*big.Int)
		out := []any{}
		if n.Sign() <= 0 {
			return out
		}
		if !n.IsInt64() || n.Int64() > int64(^uint(0)>>1) {
			fail("E_VALUE: range too large")
		}
		for j := 0; j < int(n.Int64()); j++ {
			out = append(out, integer(j))
		}
		return out
	}
	fail("E_BIR: unknown or invalid core operation %q", name)
	return nil
}
