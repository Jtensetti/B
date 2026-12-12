package main

import (
	"bytes"
	"crypto/sha256"
	"encoding/binary"
	"encoding/json"
	"fmt"
	"math"
	"strings"
	"testing"
)

func TestPreviewColors(t *testing.T) {
	source := "fn keep(x: Color) -> Color = x\n" +
		"let first: Color = mix_rgb(3, 10, 255)\n" +
		"let other = hex_color(\"#fFF\")\n" +
		"print keep(first)\nprint color_contrast(first, other)\n" +
		"print write_typed_json([first, other])\n" +
		"print color_contrast(hex_color(\"#000\"), other)\n" +
		"print hex_color(\"#Aa2\\n\")\n"
	p, links := compileSource("palette.bee", source, "0.39-preview", nil)
	raw, err := json.Marshal(p)
	if err != nil {
		t.Fatal(err)
	}
	p = loadProgram(raw)
	attach(p, nil, links)
	var out bytes.Buffer
	execute(p, strings.NewReader(""), &out)
	if out.String() != "#030aff\n8.429373703915534\n[\"#030aff\", \"#ffffff\"]\n21.0\n#aaaa22\n" {
		t.Fatal(out.String())
	}
}

func TestPreviewColorDiagnostics(t *testing.T) {
	for source, code := range map[string]string{
		"print hex_color(\"abc\")":                          "E_COLOR",
		"let x = \"#fffz\"\nprint hex_color(x)":             "E_COLOR",
		"print mix_rgb(255 + 1, 0, 0)":                      "E_COLOR",
		"let x = -1\nprint mix_rgb(0, x, 0)":                "E_COLOR",
		"print mix_rgb(0, 0, 18446744073709551616)":         "E_COLOR",
		"print mix_rgb(0, true, 0)":                         "E_TYPE",
		"print hex_color(3)":                                "E_TYPE",
		"print color_contrast(\"#123\", \"#abc\")":          "E_TYPE",
		"print mix_rgb(1, 2)":                               "E_ARITY",
		"print hex_color()":                                 "E_ARITY",
		"record Color { amount: Int }":                      "E_TYPE",
		"enum Color { Red, Blue }":                          "E_TYPE",
		"assert mix_rgb(3, 10, 255) == hex_color(\"#fff\")": "E_ASSERT",
	} {
		_, msg := jsonObservation(func() any { compileSource("input.bee", source+"\n", "0.39-preview", nil); return nil })
		if !strings.Contains(msg, code) {
			t.Fatalf("%q: expected %s, got %q", source, code, msg)
		}
	}
}

func TestPreviewColorRuntime(t *testing.T) {
	for _, test := range []struct{ source, input, want string }{
		{"print mix_rgb(as_integer(read_input()),0,255)", "255", "#ff00ff\n"},
		{"print mix_rgb(as_integer(read_input()),0,255)", "-1", ""},
		{"print mix_rgb(as_integer(read_input()),256,255)", "1", ""},
		{"print mix_rgb(as_integer(read_input()),0,255)", "18446744073709551616", ""},
		{"print hex_color(read_input())", "#Aa0", "#aaaa00\n"},
		{"print hex_color(read_input())", "#0000000", ""},
		{"let c: Color = read_json(read_input())\nprint c", "\"#ABC\"", "#aabbcc\n"},
		{"let c: List[Color] = read_json(read_input())\nprint c", "[\"#abc\", false]", ""},
	} {
		p, links := compileSource("runtime.bee", test.source+"\n", "0.39-preview", nil)
		raw, err := json.Marshal(p)
		if err != nil {
			t.Fatal(err)
		}
		p = loadProgram(raw)
		attach(p, nil, links)
		var out bytes.Buffer
		_, msg := jsonObservation(func() any { execute(p, strings.NewReader(test.input), &out); return nil })
		if out.String() != test.want || (test.want == "" && !strings.Contains(msg, "E_COLOR")) || (test.want != "" && msg != "") {
			t.Fatalf("%v: %q, %q", test, out.String(), msg)
		}
	}
}

func TestPreviewColorsPreserveLegacyRules(t *testing.T) {
	// Operations with no meaning in earlier editions must fail validation,
	// before even a preceding print can execute.
	old, _ := compileSource("color.bee", "print 1\nprint mix_rgb(1,2,3)\n", "0.39-preview", nil)
	old.Edition = "0.38"
	_, bad := jsonObservation(func() any { checkProgram(old); return nil })
	if !strings.Contains(bad, "E_BIR") {
		t.Fatal(bad)
	}
	_, msg := jsonObservation(func() any { compileSource("older.bee", "print mix_rgb(1,2,3)\n", "0.38", nil); return nil })
	if !strings.Contains(msg, "E_NAME") {
		t.Fatal(msg)
	}
	p, links := compileSource("older.bee", "record Color { a: Int }\nlet c = Color(a: 2)\nprint c.a\n", "0.38", nil)
	raw, err := json.Marshal(p)
	if err != nil {
		t.Fatal(err)
	}
	p = loadProgram(raw)
	attach(p, nil, links)
	var out bytes.Buffer
	execute(p, strings.NewReader(""), &out)
	if out.String() != "2\n" {
		t.Fatal(out.String())
	}
}

// Each channel appears in every position; the oracle is web_types.contrast_ratio
// packed as little-endian binary64 values from the reference compiler.
func TestPreviewContrastBinary64(t *testing.T) {
	digest := sha256.New()
	for i := 0; i < 256; i++ {
		a, b := [3]byte{byte(i), byte(i + 1), byte(i + 2)}, [3]byte{byte(255 - i), byte(i + 9), byte(i + 13)}
		value := colorValue("contrast_ratio", []any{canonicalColor(a), canonicalColor(b)}).(float64)
		digest.Write(binary.LittleEndian.AppendUint64(nil, math.Float64bits(value)))
	}
	if got := fmt.Sprintf("%x", digest.Sum(nil)); got != "f6aa645e60814ccd8d9962480a33a6a41085414dee778206fed8c9d8775b917f" {
		t.Fatal(got)
	}
}
