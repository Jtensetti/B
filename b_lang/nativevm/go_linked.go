//go:build bee_go_host

package main

import (
	"encoding/json"
	"errors"
	"fmt"
	"math/big"
	"reflect"
	"slices"
	"strconv"
	"unicode/utf8"
)

// The release builder supplies the concrete function. A nested slice owns
// every level of its backing storage, even when two arguments alias in Bee.
func invokeLinkedGo(fn any, args []any, outputs []int, record bool) (value any, err error) {
	defer func() {
		if p := recover(); p != nil {
			value, err = nil, fmt.Errorf("panic: %v", p)
		}
	}()
	f := reflect.ValueOf(fn)
	if f.Kind() != reflect.Func || f.IsNil() {
		return nil, errors.New("invalid linked Go function")
	}
	t := f.Type()
	if len(args) != t.NumIn() {
		return nil, fmt.Errorf("expected %d arguments", t.NumIn())
	}
	n := t.NumOut()
	fails := n > 0 && t.Out(n-1) == reflect.TypeFor[error]()
	if fails {
		n--
	}
	if (!record && (n != 1 || len(outputs) != 0)) || n+len(outputs) == 0 {
		return nil, errors.New("invalid linked Go result shape")
	}
	for i, index := range outputs {
		if index < 0 || index >= len(args) || t.In(index).Kind() != reflect.Slice || slices.Contains(outputs[:i], index) {
			return nil, errors.New("invalid linked Go output position")
		}
	}
	for i := 0; i < n; i++ {
		if !linkedGoType(t.Out(i)) {
			return nil, fmt.Errorf("unsupported Go result %s", t.Out(i))
		}
	}
	in := make([]reflect.Value, len(args))
	for i, arg := range args {
		typ := t.In(i)
		if !linkedGoType(typ) {
			return nil, fmt.Errorf("unsupported Go argument %s", typ)
		}
		in[i] = reflect.New(typ).Elem()
		if err := setLinkedGoValue(in[i], arg); err != nil {
			if err == errLinkedGoRange {
				// Error paths depend on the Go SDK (e.g. slice indexes).
				// Ask the original wire decoder only on a failed conversion.
				raw := render(linkedGoRangeInput(arg), "compact")
				if diagnostic := json.Unmarshal([]byte(raw), reflect.New(typ).Interface()); diagnostic != nil {
					return nil, diagnostic
				}
			}
			return nil, err
		}
	}
	var out []reflect.Value
	if t.IsVariadic() {
		out = f.CallSlice(in)
	} else {
		out = f.Call(in)
	}
	// A provider error takes precedence over all partial or invalid values.
	if fails && !out[n].IsNil() {
		return nil, out[n].Interface().(error)
	}
	if !record {
		return linkedGoValue(out[0])
	}
	result := newObject()
	for i := 0; i < n; i++ {
		v, err := linkedGoValue(out[i])
		if err != nil {
			return nil, err
		}
		result.set("v"+strconv.Itoa(i), v)
	}
	for _, i := range outputs {
		v, err := linkedGoValue(in[i])
		if err != nil {
			return nil, err
		}
		result.set("a"+strconv.Itoa(i), v)
	}
	// The generated Go worker emits a JSON object in lexical key order.
	slices.Sort(result.keys)
	return result, nil
}

func linkedGoType(t reflect.Type) bool {
	for t.Kind() == reflect.Slice {
		if t.PkgPath() != "" {
			// The discovery adapter also admits named byte slices.
			return t.Elem() == reflect.TypeFor[byte]()
		}
		t = t.Elem()
	}
	if t.PkgPath() != "" {
		return false
	}
	switch t.Kind() {
	case reflect.String, reflect.Bool, reflect.Int, reflect.Int8, reflect.Int16, reflect.Int32, reflect.Int64,
		reflect.Uint, reflect.Uint8, reflect.Uint16, reflect.Uint32, reflect.Uint64:
		return true
	}
	return false
}

var errLinkedGoRange = errors.New("integer outside Go argument range")

func linkedGoRangeInput(input any) any {
	switch xs := input.(type) {
	case *storedOctets:
		return xs.materialize()
	case *packedInts:
		return xs.materialize()
	case []any:
		values := make([]any, len(xs))
		for i, v := range xs {
			values[i] = linkedGoRangeInput(v)
		}
		return values
	}
	return input
}

// Directly copy raw octets or validate boxed integers once. No per-byte
// reflection, and a zero-length Bee list stays non-nil on the Go side.
func linkedGoBytes(value any) ([]byte, error) {
	switch xs := value.(type) {
	case *storedOctets:
		if xs.boxed == nil {
			dst := make([]byte, len(xs.raw))
			copy(dst, xs.raw)
			return dst, nil
		}
		return linkedGoBytes(xs.boxed)
	case *packedInts:
		dst := make([]byte, xs.size())
		for i := range dst {
			n := xs.at(i)
			if uint64(n) > 255 {
				return nil, errLinkedGoRange
			}
			dst[i] = byte(n)
		}
		return dst, nil
	case []any:
		dst := make([]byte, len(xs))
		for i, x := range xs {
			n, ok := x.(*big.Int)
			if !ok || n == nil {
				return nil, errors.New("expected Int in byte list")
			}
			if n.Sign() < 0 || n.BitLen() > 8 {
				return nil, errLinkedGoRange
			}
			dst[i] = byte(n.Uint64())
		}
		return dst, nil
	}
	return nil, errors.New("expected byte list")
}

func setLinkedGoValue(dst reflect.Value, value any) error {
	switch dst.Kind() {
	case reflect.String:
		if s, ok := value.(string); ok {
			if !utf8.ValidString(s) {
				return errors.New("Go argument contains invalid UTF-8")
			}
			dst.SetString(s)
			return nil
		}
	case reflect.Bool:
		if b, ok := value.(bool); ok {
			dst.SetBool(b)
			return nil
		}
	case reflect.Int, reflect.Int8, reflect.Int16, reflect.Int32, reflect.Int64:
		if n, ok := value.(*big.Int); ok && n != nil {
			if !n.IsInt64() || dst.OverflowInt(n.Int64()) {
				return errLinkedGoRange
			}
			dst.SetInt(n.Int64())
			return nil
		}
	case reflect.Uint, reflect.Uint8, reflect.Uint16, reflect.Uint32, reflect.Uint64:
		if n, ok := value.(*big.Int); ok && n != nil {
			if !n.IsUint64() || dst.OverflowUint(n.Uint64()) {
				return errLinkedGoRange
			}
			dst.SetUint(n.Uint64())
			return nil
		}
	case reflect.Slice:
		if dst.Type().Elem().Kind() == reflect.Uint8 {
			b, err := linkedGoBytes(value)
			if err != nil {
				return err
			}
			dst.SetBytes(b)
			return nil
		}
		switch xs := value.(type) {
		case *storedOctets:
			value = xs.materialize()
		case *packedInts:
			value = xs.materialize()
		}
		if xs, ok := value.([]any); ok {
			dst.Set(reflect.MakeSlice(dst.Type(), len(xs), len(xs)))
			for i, x := range xs {
				if err := setLinkedGoValue(dst.Index(i), x); err != nil {
					return err
				}
			}
			return nil
		}
	}
	return fmt.Errorf("expected Go %s argument, got %T", dst.Type(), value)
}

func linkedGoValue(src reflect.Value) (any, error) {
	switch src.Kind() {
	case reflect.String:
		s := src.String()
		if !utf8.ValidString(s) {
			return nil, errors.New("Go result contains invalid UTF-8")
		}
		return s, nil
	case reflect.Bool:
		return src.Bool(), nil
	case reflect.Int, reflect.Int8, reflect.Int16, reflect.Int32, reflect.Int64:
		return big.NewInt(src.Int()), nil
	case reflect.Uint, reflect.Uint8, reflect.Uint16, reflect.Uint32, reflect.Uint64:
		return new(big.Int).SetUint64(src.Uint()), nil
	case reflect.Slice:
		if src.IsNil() {
			return nil, nil
		}
		if src.Type().Elem().Kind() == reflect.Uint8 {
			return inputOctets(src.Bytes()), nil
		}
		list := make([]any, src.Len())
		for i := range list {
			v, err := linkedGoValue(src.Index(i))
			if err != nil {
				return nil, err
			}
			list[i] = v
		}
		return list, nil
	}
	return nil, fmt.Errorf("unsupported Go result %s", src.Type())
}
