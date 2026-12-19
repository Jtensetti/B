package main

import (
	"cmp"
	"fmt"
	"io"
	"math"
	"math/big"
	"slices"
	"sort"
	"strconv"
	"strings"
	"unicode/utf8"
)

const maxPreviewFixedPlaces = 4096

type arity struct{ min, max int }

var wordArity = func() map[string]arity {
	table := map[string]arity{}
	for shape, names := range map[arity]string{
		{0, 0}: "stdin_text stdin_text_preview stdin_bytes read_line",
		{1, 1}: "hex len abs round_even round_even_preview round_away round_away_preview scalar to_text to_float to_float_preview to_int json_encode sorted keys values text range ceil floor upper lower trim sum to_json min_of max_of str_lower str_upper str_trim",
		{2, 2}: "contrast_ratio min max to_fixed to_fixed_preview money_add money_sub money_mul div_euclid rem_euclid rem_trunc str_contains contains str_starts starts_with str_ends ends_with str_split split str_join join",
		{3, 3}: "rgb str_replace replace clamp", {1, 2}: "round",
	} {
		for _, name := range strings.Fields(names) {
			table[name] = shape
		}
	}
	return table
}()

func exactMoneyRat(v any) *big.Rat {
	if i, ok := v.(*big.Int); ok {
		return new(big.Rat).SetInt(i)
	}
	s := strconv.FormatFloat(num(v), 'g', -1, 64)
	r, ok := new(big.Rat).SetString(s)
	if !ok {
		return new(big.Rat).SetFloat64(num(v))
	}
	return r
}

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

// Size the result directly from the immutable list. Validate every part
// before the separator, including when a singleton can be returned as-is.
func joinText(parts []any, separator any) any {
	n := 0
	overflow := false
	for _, part := range parts {
		size := len(part.(string))
		if size > math.MaxInt-n {
			overflow = true
		} else {
			n += size
		}
	}
	sep := separator.(string)
	switch len(parts) {
	case 0:
		return ""
	case 1:
		return parts[0]
	}
	gaps := len(parts) - 1
	if overflow || len(sep) >= math.MaxInt/gaps || len(sep)*gaps > math.MaxInt-n {
		panic("strings: Join output length overflow")
	}
	var out strings.Builder
	out.Grow(n + len(sep)*gaps)
	out.WriteString(parts[0].(string))
	for _, part := range parts[1:] {
		out.WriteString(sep)
		out.WriteString(part.(string))
	}
	return out.String()
}

func (m *machine) word(name string, args []any) any {
	if value, ok := experimentalWord(name, args); ok {
		return value
	}
	if name == "stdin_text" || name == "stdin_text_preview" {
		text, err := readProgramText(m.in, m.inputSource)
		if err != nil {
			fail("E_IO: %v", err)
		}
		if name == "stdin_text_preview" {
			if !utf8.ValidString(text) {
				fail("E_VALUE: invalid UTF-8 in read_input")
			}
			if strings.IndexByte(text, '\r') >= 0 {
				text = strings.ReplaceAll(strings.ReplaceAll(text, "\r\n", "\n"), "\r", "\n")
			}
		}
		return text
	}
	if name == "stdin_bytes" {
		raw, err := readProgramInput(m.in, m.inputSource)
		if err != nil {
			fail("E_IO: %v", err)
		}
		return inputOctets(raw)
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
	case "hex", "rgb", "contrast_ratio":
		require(m.preview, "color operations require 0.39-preview")
		return colorValue(name, args)
	case "len":
		if list, ok := listItems(v); ok {
			return m.computedInteger(int64(len(list)))
		}
		switch x := v.(type) {
		case string:
			return m.computedInteger(int64(utf8.RuneCountInString(x)))
		case *object:
			return m.computedInteger(int64(len(x.keys)))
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
	case "money_add", "money_sub", "money_mul":
		a, b := exactMoneyRat(args[0]), exactMoneyRat(args[1])
		var out *big.Rat
		switch name {
		case "money_add":
			out = new(big.Rat).Add(a, b)
		case "money_sub":
			out = new(big.Rat).Sub(a, b)
		default:
			out = new(big.Rat).Mul(a, b)
		}
		f, _ := out.Float64()
		return f
	case "clamp":
		x, lo, hi := args[0], args[1], args[2]
		if compare("<", x, lo) {
			return lo
		}
		if compare(">", x, hi) {
			return hi
		}
		return x
	case "to_fixed_preview":
		d := args[1].(*big.Int)
		if !d.IsInt64() || d.Int64() < 0 || d.Int64() > maxPreviewFixedPlaces {
			fail("E_VALUE: show_decimals decimals must be between 0 and %d", maxPreviewFixedPlaces)
		}
		return fmt.Sprintf("%.*f", int(d.Int64()), num(v))
	case "to_fixed":
		d := args[1].(*big.Int).Int64()
		if d < 0 {
			fail("E_VALUE: to_fixed decimals must be >= 0")
		}
		return fmt.Sprintf("%.*f", int(d), num(v))
	case "min_of", "max_of":
		return minmax(strings.TrimSuffix(name, "_of"), mustList(v))
	case "round_even":
		return exactInt(math.RoundToEven(num(v)))
	case "round_away_preview":
		if i, ok := v.(*big.Int); ok {
			return i
		}
		return exactInt(math.Round(num(v)))
	case "round_away":
		f := num(v)
		if f >= 0 {
			return exactInt(math.Floor(f + 0.5))
		}
		return exactInt(math.Ceil(f - 0.5))
	case "round", "round_even_preview":
		// Both round to even and preserve Int inputs. Older Combs still
		// execute round_even above, including the original float64 conversion.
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
			if m.preview {
				s = trimNumericInput(s)
				if small, err := strconv.ParseInt(s, 10, 64); err == nil {
					return big.NewInt(small)
				}
			} else {
				s = strings.TrimSpace(s)
			}
			n, good := new(big.Int).SetString(s, 10)
			if !good {
				fail("E_VALUE: invalid Int")
			}
			return n
		}
		return exactInt(num(v))
	case "to_float", "to_float_preview":
		if s, ok := v.(string); ok {
			if name == "to_float_preview" {
				s = decimalInput(s)
				unsigned := strings.TrimPrefix(strings.TrimPrefix(s, "+"), "-")
				if strings.HasPrefix(unsigned, "0x") || strings.HasPrefix(unsigned, "0X") {
					fail("E_VALUE: invalid Float")
				}
			} else {
				s = strings.TrimSpace(s)
			}
			f, err := strconv.ParseFloat(s, 64)
			if err != nil || math.IsNaN(f) || math.IsInf(f, 0) {
				fail("E_VALUE: invalid Float")
			}
			return f
		}
		f := num(v)
		if math.IsNaN(f) || math.IsInf(f, 0) {
			fail("E_VALUE: nonfinite Float")
		}
		return f
	case "text", "to_text":
		if x, ok := v.(bool); ok {
			return strconv.FormatBool(x)
		}
		if v == nil && name == "to_text" {
			return "none"
		}
		return render(v, "print")
	case "to_json":
		return render(v, "json")
	case "json_encode":
		return render(v, "compact")
	case "str_contains", "contains":
		return strings.Contains(v.(string), args[1].(string))
	case "str_starts", "starts_with":
		return strings.HasPrefix(v.(string), args[1].(string))
	case "str_ends", "ends_with":
		return strings.HasSuffix(v.(string), args[1].(string))
	case "lower", "str_lower":
		return bCase(v.(string), false)
	case "upper", "str_upper":
		return bCase(v.(string), true)
	case "trim", "str_trim":
		return strings.TrimFunc(v.(string), bWhitespace)
	case "str_split", "split":
		sep := args[1].(string)
		if sep == "" {
			fail("E_VALUE: empty separator")
		}
		rest := v.(string)
		out := make([]any, strings.Count(rest, sep)+1)
		for i := 0; i < len(out)-1; i++ {
			head, tail, _ := strings.Cut(rest, sep)
			out[i], rest = head, tail
		}
		out[len(out)-1] = rest
		return out
	case "str_join", "join":
		return joinText(mustList(v), args[1])
	case "str_replace", "replace":
		return strings.ReplaceAll(v.(string), args[1].(string), args[2].(string))
	case "sorted":
		return sortedValues(mustList(v))
	case "keys", "values":
		o := v.(*object)
		out := make([]any, len(o.keys))
		for i, k := range o.keys {
			if name == "keys" {
				out[i] = k
			} else {
				out[i] = o.value(i)
			}
		}
		return out
	case "sum":
		return total(mustList(v))
	case "range":
		end := rangeLength(v.(*big.Int))
		var integers typedJSONIntBlocks
		out := make([]any, 0, min(end, 4096))
		for j := 0; j < end; j++ {
			out = append(out, m.rangeInteger(j, &integers))
		}
		return out
	}
	fail("E_BIR: unknown or invalid core operation %q", name)
	return nil
}

// Copy before sorting. Fast homogeneous routes keep exact values and signed
// zero order; mixed and NaN-containing lists retain the stable comparator.
func sortedValues(values []any) []any {
	out := append([]any{}, values...)
	if len(out) < 2 {
		return out
	}
	switch out[0].(type) {
	case *big.Int:
		all := true
		for _, x := range out {
			if i, ok := x.(*big.Int); !ok || i == nil {
				all = false
				break
			}
		}
		if all {
			if !orderInt64(values, out) {
				slices.SortFunc(out, func(a, b any) int { return a.(*big.Int).Cmp(b.(*big.Int)) })
			}
			return out
		}
	case float64:
		// Finite values and infinities have one representation per
		// numeric value, except signed zero. NaN's historical ordering
		// is not a total order; keep the existing path if present.
		all, negativeZero, positiveZero := true, false, false
		for _, x := range out {
			f, ok := x.(float64)
			if !ok || math.IsNaN(f) {
				all = false
				break
			}
			if f == 0 {
				if math.Signbit(f) {
					negativeZero = true
				} else {
					positiveZero = true
				}
			}
		}
		if all {
			slices.SortFunc(out, func(a, b any) int { return cmp.Compare(a.(float64), b.(float64)) })
			if negativeZero && positiveZero {
				// Restore the original order of the only distinguishable
				// equal values. All callers still receive a fresh list.
				i, _ := slices.BinarySearchFunc(out, float64(0), func(x any, zero float64) int {
					return cmp.Compare(x.(float64), zero)
				})
				for _, x := range values {
					if x.(float64) == 0 {
						out[i] = x
						i++
					}
				}
			}
			return out
		}
	case string:
		all := true
		for _, x := range out {
			if _, ok := x.(string); !ok {
				all = false
				break
			}
		}
		if all {
			slices.SortFunc(out, func(a, b any) int { return strings.Compare(a.(string), b.(string)) })
			return out
		}
	}
	sort.SliceStable(out, func(i, j int) bool { return compare("<", out[i], out[j]) })
	return out
}

func rangeLength(n *big.Int) int {
	if n.Sign() <= 0 {
		return 0
	}
	if !n.IsInt64() || n.Int64() > int64(^uint(0)>>1) {
		fail("E_VALUE: range too large")
	}
	return int(n.Int64())
}
