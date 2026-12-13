//go:build bee_go_host

package main

import (
	"bytes"
	"encoding/hex"
	"encoding/json"
	"errors"
	"reflect"
	"sort"
	"strings"
	"testing"
)

func checkLinkedGo(t *testing.T, fn any, args []any, outputs []int, record bool, want string) {
	t.Helper()
	got, err := invokeLinkedGo(fn, args, outputs, record)
	if err != nil {
		t.Fatalf("%T: %v", fn, err)
	}
	if text := render(got, "compact"); text != want {
		t.Errorf("%T: got %s, want %s", fn, text, want)
	}
}

func TestLinkedGoResults(t *testing.T) {
	checkLinkedGo(t, strings.Cut, []any{"äpple:40", ":"}, nil, true,
		"{\"v0\":\"äpple\",\"v1\":\"40\",\"v2\":true}")
	sep := &packedInts{small: []int32{58}}
	checkLinkedGo(t, bytes.Cut, []any{&storedOctets{raw: []byte("a")}, sep}, nil, true,
		"{\"v0\":[97],\"v1\":null,\"v2\":false}")
	checkLinkedGo(t, bytes.Cut, []any{&storedOctets{boxed: inputOctets([]byte("a:"))}, sep}, nil, true,
		"{\"v0\":[97],\"v1\":[],\"v2\":true}")
	checkLinkedGo(t, bytes.Clone, []any{[]any(nil)}, nil, false, "[]")
	checkLinkedGo(t, bytes.TrimSpace, []any{inputOctets([]byte(" "))}, nil, true, "{\"v0\":null}")
	checkLinkedGo(t, func() [][]byte { return [][]byte{nil, {}, {255}} }, nil, nil, false, "[null,[],[255]]")
	type packet []byte
	checkLinkedGo(t, func(b packet) packet { return b }, []any{parseJSON("[255]")}, nil, false, "[255]")
	checkLinkedGo(t, func(r rune, b bool) (bool, string) { return !b, string(r) }, []any{integer('å'), true}, nil, true,
		"{\"v0\":false,\"v1\":\"å\"}")
	checkLinkedGo(t, func(u uint64, s int64) (uint64, int64) { return u, s },
		parseJSON("[18446744073709551615,-9223372036854775808]").([]any), nil, true,
		"{\"v0\":18446744073709551615,\"v1\":-9223372036854775808}")
}

func TestLinkedGoMutation(t *testing.T) {
	dst := &storedOctets{raw: []byte{0, 0}}
	checkLinkedGo(t, hex.Decode, []any{dst, inputOctets([]byte("41ff"))}, []int{0, 1}, true,
		"{\"a0\":[65,255],\"a1\":[52,49,102,102],\"v0\":2}")
	got, err := invokeLinkedGo(hex.Decode, []any{dst, inputOctets([]byte("414Z"))}, []int{0}, true)
	if got != nil || !errors.Is(err, hex.InvalidByteError('Z')) {
		t.Errorf("partial decode returned (%v, %v)", got, err)
	}
	if dst.boxed != nil || !bytes.Equal(dst.raw, []byte{0, 0}) {
		t.Errorf("stored bytes materialized or mutated: %#v", dst)
	}
	xs := &packedInts{data: []int64{5, 3}}
	checkLinkedGo(t, sort.Ints, []any{xs}, []int{0}, true, "{\"a0\":[3,5]}")
	if xs.at(0) != 5 || xs.at(1) != 3 {
		t.Error("packed integer list mutated")
	}
	row := []any{integer(1)}
	checkLinkedGo(t, func(rows ...[]byte) [][]byte {
		rows[0][0] = 42
		return rows
	}, []any{[]any{row, row}}, []int{0}, true, "{\"a0\":[[42],[1]],\"v0\":[[42],[1]]}")
	if render(row, "compact") != "[1]" {
		t.Error("boxed list mutated")
	}
	checkLinkedGo(t, func(xs ...uint32) bool { return xs != nil && len(xs) == 0 }, []any{[]any{}}, nil, false, "true")
}

func TestLinkedGoOverflow(t *testing.T) {
	// Match the generated worker on either side of SDK changes to error paths.
	for _, tc := range []struct {
		fn  any
		raw string
		arg any
	}{
		{func(int8) bool { return true }, "128", nil},
		{func(uint8) bool { return true }, "-1", nil},
		{func(int64) bool { return true }, "-9223372036854775809", nil},
		{func(uint64) bool { return true }, "18446744073709551616", nil},
		{bytes.Clone, "[1,2,256]", nil},
		{bytes.Clone, "[1,-1]", &packedInts{data: []int64{1, -1}}},
		{func([]int8) bool { return true }, "[0,-129]", nil},
		{func([][]uint8) bool { return true }, "[[65],[0,256]]", []any{&storedOctets{raw: []byte{65}}, &packedInts{small: []int32{0, 256}}}},
	} {
		if tc.arg == nil {
			tc.arg = parseJSON(tc.raw)
		}
		want := json.Unmarshal([]byte(tc.raw), reflect.New(reflect.TypeOf(tc.fn).In(0)).Interface())
		got, err := invokeLinkedGo(tc.fn, []any{tc.arg}, nil, false)
		if got != nil || err == nil || want == nil || err.Error() != want.Error() {
			t.Errorf("%T(%s): got (%v, %v), want (nil, %v)", tc.fn, tc.raw, got, err, want)
		}
	}
}

func TestLinkedGoFailures(t *testing.T) {
	invalid := string([]byte{0xff})
	sentinel := errors.New("bad provider input")
	got, err := invokeLinkedGo(func() (string, error) { return invalid, sentinel }, nil, nil, false)
	if got != nil || !errors.Is(err, sentinel) {
		t.Errorf("provider error replaced: (%v, %v)", got, err)
	}
	for _, tc := range []struct {
		fn   any
		want string
	}{
		{func() string { panic("host stopped") }, "panic: host stopped"},
		{func() [][]string { return [][]string{{invalid}} }, "Go result contains invalid UTF-8"},
	} {
		got, err := invokeLinkedGo(tc.fn, nil, nil, false)
		if got != nil || err == nil || err.Error() != tc.want {
			t.Errorf("%T: got (%v, %v), want (nil, %q)", tc.fn, got, err, tc.want)
		}
	}
}

func TestLinkedGoRejectsBeforeCall(t *testing.T) {
	touched := false
	fn := func([]byte) int { touched = true; return 0 }
	args := []any{[]any{integer(1)}}
	for _, tc := range []struct {
		fn      any
		args    []any
		outputs []int
		record  bool
	}{
		{fn, nil, nil, false},
		{fn, args, []int{-1}, true},
		{fn, args, []int{1}, true},
		{fn, args, []int{0, 0}, true},
		{fn, args, []int{0}, false},
		{fn, []any{[]any{true}}, nil, false},
		{fn, []any{nil}, nil, false},
		{func() float64 { touched = true; return 1 }, nil, nil, false},
		{func(*int) bool { touched = true; return true }, []any{nil}, nil, false},
		{func() (bool, bool) { touched = true; return true, true }, nil, nil, false},
		{func() { touched = true }, nil, nil, true},
	} {
		got, err := invokeLinkedGo(tc.fn, tc.args, tc.outputs, tc.record)
		if got != nil || err == nil || touched {
			t.Fatalf("malformed call %T: (%v, %v), touched=%v", tc.fn, got, err, touched)
		}
	}
}
