"""Generate native reduction from checked invoice Comb, not handwritten policy."""
import json
from pathlib import Path
import sys
from clock_lower import Lower, TYPES, RECORDS, need

ENTRY = (("amount_cents", "Int"), ("status", "Text"))
LABELS = ["rows","bad_status","bad_amount","settled_count","settled_cents","pending_count","pending_cents"]

def compile_invoice(p):
    emit = Lower(p)
    TYPES["Entry"] = "invoiceEntry"
    RECORDS["Entry"] = ENTRY
    need([(f["name"],f["type"]) for f in emit.records["Entry"]] == list(ENTRY), "unexpected entry fields")
    candidates = [s["expression"] for s in p["statements"]
                  if s.get("expression",{}).get("op") == "summarize"]
    need(len(candidates) == 1, "expected one checked summary")
    summary = candidates[0]
    meta, args = summary["value"], summary["operands"]
    need(args[0] == {"op":"name","type":"List[Entry]","value":"rows"}, "summary must consume already checked rows")
    need([(f["name"],f["type"]) for f in emit.records[summary["type"]]]
         == [(name,"Int") for name in LABELS], "unexpected summary fields")
    need(len(meta["fields"]) == len(LABELS), "wrong number of reductions")
    wrapper = '''
package main
import "math/big"

type invoiceEntry struct { amount_cents int64; status string }
type invoiceBail struct{}
func bee_add(a,b int64) int64 {
 c:=a+b
 if (b>0 && c<a) || (b<0 && c>a) { panic(invoiceBail{}) }
 return c
}

func compiledInvoice(rows []invoiceEntry) (s [7]int64, ok bool) {
 defer func() { if p:=recover(); p!=nil {
  if _,matched:=p.(invoiceBail); !matched { panic(p) }; ok=false
 } }()
 for _, row:=range rows {
'''
    for i, (name, reducer, data, check, default) in enumerate(meta["fields"]):
        need(name == LABELS[i] and reducer in ("sum","count") and default is None,
             "only ordered int sums/counts")
        if reducer == "count":
            need(data is None, "count cannot read a value")
            value = "int64(1)"
        else:
            need(type(data) is int and 0<data<len(args), "invalid reducer operand")
            value, typ = emit.expr(args[data], {meta["binder"]:("row","Entry")})
            need(typ == "Int", "sum must consume Int")
        condition = None
        if check is not None:
            need(type(check) is int and 0<check<len(args), "invalid reducer guard")
            condition, typ = emit.expr(args[check], {meta["binder"]:("row","Entry")})
            need(typ == "Bool", "reducer guard must be Bool")
        line = f"s[{i}] = bee_add(s[{i}], {value})"
        wrapper += (f" if {condition} {{ {line} }}" if condition else " " + line) + "\n"
    need(not emit.done, "unexpected function in reducer")
    keys = ", ".join(json.dumps(k) for k in LABELS)
    return wrapper + '''
 }
 return s,true
}

func invoiceKernel(value any) (*object,bool) {
 input,ok:=value.([]any)
 if !ok { return nil,false }
 rows:=make([]invoiceEntry,len(input))
 for i,value:=range input {
  obj,yes:=value.(*object); if !yes { return nil,false }
  cents,yes:=obj.data["amount_cents"].(*big.Int); if !yes || !cents.IsInt64() { return nil,false }
  status,yes:=obj.data["status"].(string); if !yes { return nil,false }
  rows[i]=invoiceEntry{cents.Int64(),status}
 }
 n,ok:=compiledInvoice(rows)
 if !ok { return nil,false }
 obj:=newObject()
 for i, key:=range [...]string{KEYS} { obj.set(key,big.NewInt(n[i])) }
 return obj,true
}
'''.replace("KEYS",keys)

if __name__=="__main__":
    print(compile_invoice(json.loads(Path(sys.argv[1]).read_text())),end="")
