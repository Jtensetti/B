package main

import (
	"math"
	"math/big"
	"strings"
)

// Foreign signatures use Bee Int, but a C integer has a narrower domain.
// Only use facts independent of variables: values whose scope or data is not
// known still go through the checked runtime conversion.
func (c *checker) verifyNativeIntegerArguments(f *stmt, args []*expr) {
	descriptor, _ := f.Expression.Value.(string)
	parts := strings.SplitN(descriptor, ":", 4)
	if len(parts) < 3 {
		return
	}
	for i, arg := range args {
		kind := parts[2]
		switch {
		case kind == "i32", kind == "f64_i32_f64" && i == 0, kind == "f64_f64_i32" && i == 1:
			kind = "i32"
		case kind == "u64_text" && i == 0:
			kind = "u64"
		case kind == "i64":
		default:
			continue
		}
		raw, known := constantValue(arg, nil, c.proofMachine())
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
