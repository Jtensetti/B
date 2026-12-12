package main

import (
	"fmt"
	"strings"
	"testing"
)

func TestRecordIntegerCursorAgreement(t *testing.T) {
	for _, digits := range []string{
		"", "-", "00", "01", "0", "7", "1.0", "7e4", "true", "1_2",
		"99999999999999999", "999999999999999999", "1000000000000000000",
		"9223372036854775807", "9223372036854775808", "0000000000000000000", strings.Repeat("9", 80),
	} {
		for _, sign := range []string{"", "-", "+"} {
			for _, space := range []string{"", "\n\r\t "} {
				input := space + sign + digits + " ,"
				plain, record := orderedJSONCursor{rest: input}, orderedJSONCursor{rest: input}
				a, ok := plain.int64()
				b, valid := record.recordInt()
				if ok != valid || ok && a != b || plain.rest != record.rest {
					t.Fatalf("changed integer or suffix for %q: %v %v %q / %v %v %q", input, a, ok, plain.rest, b, valid, record.rest)
				}
			}
		}
	}
}

func TestRecordCachedKeysAndLateDiagnostics(t *testing.T) {
	m := typedJSONTestMachine()
	rows := make([]string, 600)
	for i := range rows {
		switch i / 100 {
		case 0, 5:
			rows[i] = fmt.Sprintf(`{"amount":%d,"status":"å"}`, i)
		case 1, 4:
			rows[i] = fmt.Sprintf(`{"st\u0061tus" : "🐝", "amount" : -%d}`, i)
		case 2:
			rows[i] = `{"amount":9223372036854775808,"status":"large"}`
		case 3:
			rows[i] = `{"status":"late",` + strings.Repeat(" ", 129) + `"amount":-9223372036854775808}`
		}
	}
	prefix := "[" + strings.Join(rows, ",")
	if data, _, ok := m.scanTypedJSONRecords(prefix+"]", "List[Entry]"); !ok || len(data) != len(rows) {
		t.Fatal("valid record list missed typed scanner")
	}
	assertTypedJSONMatches(t, m, prefix+"]")
	for _, suffix := range []string{
		`{"amount":3,"amount":5}`,
		`{"status":"a","status":"b"}`,
		`{"amount":5,"statu":false}`,
		`{"amount":5,"status\u005f":"value"}`,
		`{"amount":7,"status" "bad"}`,
		`{"amount":9e300,"status":"late"}`,
		`{"amount":0000000000000000001,"status":"late"}`,
		`{"amount":-1234567890123456789,"status":"late"}`,
		`{"status":"ok","amount":7}`,
	} {
		assertTypedJSONMatches(t, m, prefix+","+suffix+"]")
	}
}

func TestRecordCachedColumnOrder(t *testing.T) {
	m := &machine{rules: 1, records: map[string][]field{
		"Event": {{Name: "key", Type: "Text"}, {Name: "key_id", Type: "Int"}, {Name: "enabled", Type: "Bool"}},
	}}
	prefix := "[" + strings.Repeat(`{"key_id":-121,"key":"ok","enabled":true},{"enabled":false,"key_id":-5,"key":"ok"},`, 160)
	for _, final := range []string{
		`{"enabled":true,"key_id":18,"key":"ok"}`,
		`{"key":"changed","key_id":9223372036854775808,"enabled":false}`,
		`{"key_id":12,"key_id":-7,"enabled":true}`,
		`{"enabled":true,"key":"x","enabled":false}`,
		`{"key_id":2,"key":"ok","enable\u0064":false}`,
		`{"key_id":2,"key":"ok","enabled":false,"k\u0065y":"changed"}`,
		`{"enabled":true,"key":7,"key_id":12}`,
	} {
		input := prefix + final + "]"
		got, err := jsonObservation(func() any { return m.decodeTypedJSON(input, "List[Event]") })
		want, expected := jsonObservation(func() any { return m.guard(parseJSON(input), "List[Event]") })
		if got != want || err != expected {
			t.Fatal("schema or error changed", final, err, expected)
		}
	}
}
