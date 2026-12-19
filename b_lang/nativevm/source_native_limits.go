package main

import (
	"math"
	"math/big"
	"strings"
	"unicode/utf8"
)

// Foreign signatures use Bee Int, but a C integer has a narrower domain.
// Include already evaluated immutable top-level bindings when there is no
// local scope. Local and runtime inputs still use checked conversion.
func (c *checker) verifyNativeIntegerArguments(f *stmt, args []*expr) {
	descriptor, _ := f.Expression.Value.(string)
	parts := strings.SplitN(descriptor, ":", 4)
	if len(parts) < 3 {
		return
	}
	var facts map[string]any
	if !c.inLocalScope {
		facts = c.constants
	}
	firstSize := -1
	for i, arg := range args {
		kind := parts[2]
		switch {
		case kind == "i32", kind == "f64_i32_f64" && i == 0, kind == "f64_f64_i32" && i == 1:
			kind = "i32"
		case (kind == "u64_text" || kind == "u64_bytes" || kind == "u64_seed_last_bytes") && i == 0:
			kind = "u64"
		case kind == "i32_cstr" && i == 0:
			raw, known := constantValue(arg, facts, c.proofMachine())
			if s, ok := raw.(string); known && ok {
				if problem := nativeCStringProblem(s); problem != "" {
					fail("E_NATIVE_ABI: %s argument %d: %s", f.Name, i+1, problem)
				}
			}
			continue
		case (kind == "u64_bytes" || kind == "u64_seed_last_bytes") && i == 1, kind == "size_bytes" && i == 0, kind == "i32_two_bytes":
			raw, known := constantValue(arg, facts, c.proofMachine())
			if bytes, ok := listItems(raw); known && ok {
				if kind == "i32_two_bytes" {
					if i == 0 {
						firstSize = len(bytes)
					} else if firstSize >= 0 && len(bytes) != firstSize {
						fail("E_NATIVE_ABI: %s requires equal-length byte buffers", f.Name)
					}
				}
				for index, value := range bytes {
					if _, fits := nativeByteValue(value); !fits {
						fail("E_NATIVE_ABI: %s argument %d: byte at index %d must be an Int from 0 to 255", f.Name, i+1, index)
					}
				}
			}
			continue
		case kind == "i64":
		default:
			continue
		}
		raw, known := constantValue(arg, facts, c.proofMachine())
		v, integer := raw.(*big.Int)
		if !known || !integer {
			continue
		}
		var fits bool
		switch kind {
		case "i32":
			fits = v.IsInt64() && v.Int64() >= math.MinInt32 && v.Int64() <= math.MaxInt32
		case "i64":
			fits = v.IsInt64()
		case "u64":
			fits = v.IsUint64()
		}
		if !fits {
			fail("E_NATIVE_ABI: %s argument %d does not fit %s", f.Name, i+1, kind)
		}
	}
}

func nativeByteValue(value any) (byte, bool) {
	v, ok := value.(*big.Int)
	if !ok || !v.IsUint64() || v.Uint64() > 255 {
		return 0, false
	}
	return byte(v.Uint64()), true
}

func nativeCStringProblem(text string) string {
	switch {
	case len(text) > maxNativeInput:
		return "C string exceeds the native input limit"
	case strings.IndexByte(text, 0) >= 0:
		return "C string cannot contain embedded NUL"
	case !utf8.ValidString(text):
		return "C string requires valid UTF-8"
	default:
		return ""
	}
}
