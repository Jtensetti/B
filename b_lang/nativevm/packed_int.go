package main

import (
	"encoding/json"
	"math"
	"math/big"
	"slices"
	"strconv"
)

// Store exact signed words until a consumer actually requires boxed Bee Ints.
// No expression (including a read) is deferred. This representation never
// escapes scope.get into other interpreters, foreign calls or rendering.
type packedInts struct {
	data         []int64
	small        []int32
	boxed        []any
	maxMagnitude uint64
}

// A column has a single backing width. Widen losslessly when decoding
// the first value that needs it, or when a 64-bit consumer requests it.
func (xs *packedInts) size() int { return len(xs.small) + len(xs.data) }
func (xs *packedInts) at(i int) int64 {
	if xs.small != nil {
		return int64(xs.small[i])
	}
	return xs.data[i]
}
func (xs *packedInts) widen() []int64 {
	if xs.small != nil {
		xs.data = make([]int64, len(xs.small), cap(xs.small))
		for i, x := range xs.small {
			xs.data[i] = int64(x)
		}
		xs.small = nil
	}
	return xs.data
}
func (xs *packedInts) total() int64 {
	var sum int64
	for _, v := range xs.small {
		sum += int64(v)
	}
	for _, v := range xs.data {
		sum += v
	}
	return sum
}

func (xs *packedInts) materialize() []any {
	if xs.boxed == nil {
		var integers typedJSONIntBlocks
		xs.boxed = make([]any, xs.size())
		for i := range xs.boxed {
			xs.boxed[i] = integers.next(xs.at(i))
		}
	}
	return xs.boxed
}

func (m *machine) packedName(e *expr, s *scope) *packedInts {
	if m.work != nil || !m.preview || e.Op != "name" || e.Type != "List[Int]" {
		return nil
	}
	name, _ := e.Value.(string)
	xs, _ := s.raw(name).(*packedInts)
	return xs
}

func (m *machine) binding(e *expr, s *scope) any {
	if !m.preview || m.work != nil || e.Type != "List[Int]" {
		return m.eval(e, s)
	}
	// A matching guard on a successful typed decode can only recheck its type.
	inner := e
	if e.Op == "guard" && len(e.Operands) == 1 && e.Operands[0].Type == e.Type {
		inner = e.Operands[0]
	}
	if (inner.Op == "core" || inner.Op == "builtin") && inner.Value == "stdin_bytes" && len(inner.Operands) == 0 {
		raw, err := readProgramInput(m.in, m.inputSource)
		if err != nil {
			fail("E_IO: %v", err)
		}
		return &storedOctets{raw: raw}
	}
	if xs := m.storedByteName(inner, s); xs != nil {
		return xs
	}
	if len(inner.Operands) == 1 && inner.Value == "List[Int]" && (inner.Op == "builtin_from_json_preview" || inner.Op == "builtin_from_json") {
		input := m.eval(inner.Operands[0], s).(string)
		if inner.Op == "builtin_from_json_preview" && !jsonScalarEscapes(input) {
			fail("E_VALUE: Invalid JSON input: unpaired Unicode surrogate")
		}
		if xs := packJSONInts(input); xs != nil {
			return xs
		}
		return m.decodeTypedJSON(input, "List[Int]")
	}
	if len(inner.Operands) == 1 && inner.Value == "sorted" && (inner.Op == "core" || inner.Op == "builtin") {
		if xs := m.packedName(inner.Operands[0], s); xs != nil {
			return xs.ordered()
		}
	}
	return m.eval(e, s)
}

// A failed packed-column scan restarts with the exact JSON decoder,
// so a wide token need not be consumed. Up to 19 unsigned decimal digits
// fit in one word; check the signed limit before converting the magnitude.
func (p *orderedJSONCursor) packedWord() (int64, bool) {
	p.space()
	raw := p.rest
	start := 0
	if len(raw) > 0 && raw[0] == '-' {
		start = 1
	}
	var magnitude uint64
	i := start
	for i < len(raw) && raw[i] >= '0' && raw[i] <= '9' {
		if i-start == 19 {
			return 0, false
		}
		magnitude = 10*magnitude + uint64(raw[i]-'0')
		i++
	}
	if i == start || i-start > 1 && raw[start] == '0' || magnitude > uint64(math.MaxInt64)+uint64(start) {
		return 0, false
	}
	p.rest = raw[i:]
	if start != 0 {
		return int64(0 - magnitude), true
	}
	return int64(magnitude), true
}

func packJSONInts(input string) *packedInts {
	// Bound speculative work and storage on untrusted input.
	if len(input) < 512 || len(input) > 32<<20 {
		return nil
	}
	p := orderedJSONCursor{rest: input}
	if !p.take('[') {
		return nil
	}
	xs := &packedInts{}
	for xs.size() < 1<<20 {
		v, ok := p.packedWord()
		if !ok {
			return nil
		}
		// Avoid allocating and immediately discarding the narrow buffer
		// on wide columns. Mixed inputs still widen losslessly below.
		if xs.size() == 0 {
			hint := min(len(input)/6, 32768)
			if int64(int32(v)) == v {
				xs.small = make([]int32, 0, hint)
			} else {
				xs.data = make([]int64, 0, hint)
			}
		}
		if xs.small != nil && int64(int32(v)) == v {
			xs.small = append(xs.small, int32(v))
		} else {
			xs.data = append(xs.widen(), v)
		}
		mag := uint64(v)
		if v < 0 {
			mag = 0 - mag
		}
		xs.maxMagnitude = max(xs.maxMagnitude, mag)
		if p.take(']') {
			if !p.atEnd() {
				return nil
			}
			return xs
		}
		if !p.take(',') {
			return nil
		}
	}
	return nil
}

// Optional full vector ordering. Retain the original
// list for subsequent expressions. Equal Ints are indistinguishable.
var orderWords func([]int64) []int64

func (xs *packedInts) ordered() *packedInts {
	if xs.isOrdered() {
		return xs
	}
	if xs.small != nil {
		if descendingWords(xs.small) {
			return &packedInts{small: reversedWords(xs.small), maxMagnitude: xs.maxMagnitude}
		}
		if sortOwnedWords != nil && len(xs.small) >= 1024 {
			// Widen the copy only: the source remains usable by narrow reducers.
			out := &packedInts{small: xs.small, maxMagnitude: xs.maxMagnitude}
			out.widen()
			out.orderPrivate()
			return out
		}
		return &packedInts{small: radixWords(xs.small), maxMagnitude: xs.maxMagnitude}
	}
	if descendingWords(xs.data) {
		return &packedInts{data: reversedWords(xs.data), maxMagnitude: xs.maxMagnitude}
	}
	if orderWords != nil && len(xs.data) >= 1024 {
		if sorted := orderWords(xs.data); sorted != nil {
			return &packedInts{data: sorted, maxMagnitude: xs.maxMagnitude}
		}
	}
	return &packedInts{data: radixWords(xs.data), maxMagnitude: xs.maxMagnitude}
}

func reversedWords[T int32 | int64](data []T) []T {
	clone := slices.Clone(data)
	slices.Reverse(clone)
	return clone
}

// Preserve the signed width on portable engines. Each pass is stable, and
// flipping the sign bit of the last byte gives exact signed ordering.
func radixWords[T int32 | int64](data []T) []T {
	if len(data) < 256 {
		clone := slices.Clone(data)
		slices.Sort(clone)
		return clone
	}
	// The frequency of every byte is invariant under permutation.
	// Collect all eight histograms once in 8 KiB. Smaller scatter
	// fanout also reduces pressure on the L1 cache and TLB.
	var histogram [8][256]uint32
	var zero T
	_, narrow := any(zero).(int32)
	last := 7
	if narrow {
		last = 3
	}
	for _, v := range data {
		histogram[0][byte(v>>0)]++
		histogram[1][byte(v>>8)]++
		histogram[2][byte(v>>16)]++
		if narrow {
			histogram[3][byte(v>>24)^128]++
		} else {
			histogram[3][byte(v>>24)]++
			histogram[4][byte(int64(v)>>32)]++
			histogram[5][byte(int64(v)>>40)]++
			histogram[6][byte(int64(v)>>48)]++
			histogram[7][byte(int64(v)>>56)^128]++
		}
	}
	src := data
	var buffers [2][]T
	next := 0
	for digit := 0; digit <= last; digit++ {
		off := &histogram[digit]
		shift := 8 * digit
		var sign byte
		if digit == last {
			sign = 128
		}
		if off[byte(src[0]>>shift)^sign] == uint32(len(src)) {
			continue
		}
		var base uint32
		for i, n := range off {
			off[i] = base
			base += n
		}
		if buffers[next] == nil {
			buffers[next] = make([]T, len(src))
		}
		dst := buffers[next]
		for _, v := range src {
			k := byte(v>>shift) ^ sign
			dst[off[k]] = v
			off[k]++
		}
		src, next = dst, next^1
	}
	return src
}

// Normalize integer guards to a single signed less-than or equality
// comparison. Complements are derived from exact counts and sums.
type intSelection struct {
	bound         int64
	equal, invert bool
}
type intStats struct{ total, count, sum int64 }

func selectInts(e *expr, binder string) (intSelection, bool) {
	if e == nil || e.Op != "cmp" || len(e.Operands) != 2 {
		return intSelection{}, false
	}
	row, literal := e.Operands[0], e.Operands[1]
	op, _ := e.Value.(string)
	if !isIntBinder(row, binder) {
		row, literal = literal, row
		if !isIntBinder(row, binder) {
			return intSelection{}, false
		}
		switch op {
		case "<":
			op = ">"
		case ">":
			op = "<"
		case "<=":
			op = ">="
		case ">=":
			op = "<="
		}
	}
	neg := literal != nil && literal.Op == "neg" && len(literal.Operands) == 1
	if neg {
		literal = literal.Operands[0]
	}
	if literal == nil || literal.Op != "literal" || literal.Type != "Int" || len(literal.Operands) != 0 {
		return intSelection{}, false
	}
	raw, ok := literal.Value.(json.Number)
	if !ok {
		return intSelection{}, false
	}
	v, err := strconv.ParseInt(string(raw), 10, 64)
	if err != nil || neg && v == math.MinInt64 {
		return intSelection{}, false
	}
	if neg {
		v = -v
	}
	q := intSelection{bound: v}
	switch op {
	case "==", "!=":
		q.equal = true
		q.invert = op == "!="
	case "<", ">=":
		q.invert = op == ">="
	case "<=", ">":
		if v == math.MaxInt64 {
			return intSelection{}, false
		}
		q.bound++
		q.invert = op == ">"
	default:
		return intSelection{}, false
	}
	return q, true
}

func (xs *packedInts) fitsSum() bool {
	return xs.size() > 0 && xs.maxMagnitude <= math.MaxInt64/uint64(xs.size())
}

// A checked program can share its reduction layout across executions.
// Distinct comparisons each get one scan, even if several fields request
// a sum, a count or the complement of the same selection.
type packedSummaryPlan struct {
	keys   []string
	fields []packedField
	tests  []intSelection
}

type packedField struct {
	test        int // -1 includes every value
	sum, invert bool
}

func planPackedSummary(e *expr) *packedSummaryPlan {
	if len(e.Operands) == 0 {
		return nil
	}
	d, _ := e.Value.(map[string]any)
	binder, ok := d["binder"].(string)
	fields, _ := d["fields"].([]any)
	if !ok || len(fields) == 0 || len(fields) > 32 {
		return nil
	}
	operand := func(index any) *expr {
		n, ok := index.(json.Number)
		if !ok {
			return nil
		}
		i, err := n.Int64()
		if err != nil || i <= 0 || i >= int64(len(e.Operands)) {
			return nil
		}
		return e.Operands[i]
	}
	plan := &packedSummaryPlan{keys: make([]string, len(fields)), fields: make([]packedField, len(fields))}
	for i, raw := range fields {
		f, _ := raw.([]any)
		if len(f) != 5 || f[4] != nil {
			return nil
		}
		key, ok := f[0].(string)
		if !ok || slices.Contains(plan.keys[:i], key) {
			return nil
		}
		plan.keys[i] = key
		field := packedField{sum: f[1] == "sum", test: -1}
		if field.sum {
			if !isIntBinder(operand(f[2]), binder) {
				return nil
			}
		} else if f[1] != "count" || f[2] != nil {
			return nil
		}
		if f[3] != nil {
			q, ok := selectInts(operand(f[3]), binder)
			if !ok {
				return nil
			}
			field.invert = q.invert
			q.invert = false
			field.test = slices.Index(plan.tests, q)
			if field.test < 0 {
				field.test = len(plan.tests)
				plan.tests = append(plan.tests, q)
			}
		}
		plan.fields[i] = field
	}
	return plan
}

func (xs *packedInts) summary(e *expr) *object {
	// All partial sums, including complements, have to fit for this input.
	if !xs.fitsSum() {
		return nil
	}
	plan := e.selection
	if plan == nil {
		// Source execution may not have passed through a serialized BIR.
		plan = planPackedSummary(e)
		if plan == nil {
			return nil
		}
	}
	var stats [32]intStats
	for i, q := range plan.tests {
		if xs.small != nil {
			stats[i] = reduceSmall(xs.small, q.bound, q.equal, xs.maxMagnitude)
		} else {
			stats[i] = reduceInts(xs.data, q.bound, q.equal)
		}
	}
	if len(plan.tests) == 0 {
		stats[0].total = xs.total()
	}
	out := newTypedObject(plan.keys)
	for i, col := range plan.fields {
		result := int64(xs.size())
		if col.sum {
			result = stats[0].total
		}
		if col.test >= 0 {
			selected := stats[col.test].count
			if col.sum {
				selected = stats[col.test].sum
			}
			if col.invert {
				result -= selected
			} else {
				result = selected
			}
		}
		out.setTyped(i, big.NewInt(result))
	}
	return out
}

func scalarStats(data []int64, bound int64, equal bool) (r intStats) {
	for _, v := range data {
		r.total += v
		if (equal && v == bound) || (!equal && v < bound) {
			r.count++
			r.sum += v
		}
	}
	return
}

var reduceInts = scalarStats

var reduceSmall = scalarSmall

func scalarSmall(data []int32, bound int64, equal bool, _ uint64) (r intStats) {
	for _, v := range data {
		n := int64(v)
		r.total += n
		if equal && n == bound || !equal && n < bound {
			r.sum += n
			r.count++
		}
	}
	return r
}
