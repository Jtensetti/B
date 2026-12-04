from pathlib import Path
import hashlib,json,os,random,statistics,subprocess,sys,tempfile
from time import perf_counter_ns

import argparse
import io
import tarfile

from clock_aot_trial import ENGINE, HERE, patch
from invoice_lower import compile_invoice

SOURCE = "6a46a0000b1172be58795eae26d85a1d15ea963bbf68920dd20264045543e89e"

def prepare(engine, root, source):
    snapshot = subprocess.check_output(
        ["git","-C",engine,"archive",ENGINE,"b_lang/nativevm"],timeout=45)
    with tarfile.open(fileobj=io.BytesIO(snapshot)) as archive:
        archive.extractall(root, filter="data")
    vm = root/"b_lang/nativevm"
    base, aot = root/"bvm-base", root/"bvm-aot"
    go=["go","build","-buildvcs=false","-trimpath"]
    subprocess.run([*go,"-o",base,"."],cwd=vm,check=True,timeout=120)
    comb = root/"invoice.comb"
    subprocess.run([base,"build",source,"--edition","0.38","--target","comb","-o",comb],
                   check=True,timeout=30)
    raw=comb.read_bytes()
    fingerprint=hashlib.sha256(raw.strip()).hexdigest()
    ir = (vm/"ir.go").read_text()
    ir=patch(ir,"import (\n",'import (\n\t"crypto/sha256"\n')
    ir=patch(ir,"type program struct {\n","type program struct {\n\tlabInvoice bool\n")
    ir=patch(ir,"\tcheckProgram(&p)\n",
             f'\tcheckProgram(&p)\n\tp.labInvoice = fmt.Sprintf("%x",sha256.Sum256(bytes.TrimSpace(raw))) == "{fingerprint}"\n')
    machine=(vm/"machine.go").read_text()
    machine=patch(machine,"type machine struct {\n","type machine struct {\n\tlabInvoice bool\n")
    machine=patch(machine,"m := machine{global:","m := machine{labInvoice:p.labInvoice,global:")
    machine=patch(machine,'\tcase "summarize":\n\t\treturn m.summarize(e, s)', '''
    case "summarize":
        // Exact seed has one summarize whose source is a pure, already checked name.
        if m.labInvoice && m.work == nil {
            if value, ok := invoiceKernel(arg(0)); ok { return value }
        }
        return m.summarize(e, s)''')
    for file, text in {"ir.go":ir,"machine.go":machine,"invoice_kernel_lab.go":compile_invoice(json.loads(raw))}.items():
        (vm/file).write_text(text, encoding="utf-8")
    subprocess.run([*go,"-o",aot,"."],cwd=vm,check=True,timeout=120)
    return vm, comb

def probe(vm, root, comb, executable, hive):
    filename = vm / "invoice_kernel_lab_test.go"
    filename.write_text('''
package main
import (
    "bytes"
    "math/big"
    "os"
    "testing"
)
func TestInvoiceLabMustBeExplicitlySelected(t *testing.T) {
    raw, err:=os.ReadFile(os.Getenv("BEE_INVOICE_COMB"))
    if err!=nil { t.Fatal(err) }
    if !loadProgram(raw).labInvoice { t.Fatal("original Comb must activate") }
    changed:=bytes.Replace(raw,[]byte(`"value":"settled"`),[]byte(`"value":"different"`),1)
    if bytes.Equal(changed,raw) || loadProgram(changed).labInvoice { t.Fatal("modified Comb must not activate") }
    e,err:=os.Open(os.Getenv("BEE_INVOICE_NATIVE"))
    if err!=nil { t.Fatal(err) }
    defer e.Close()
    native,ok:=embedded(e)
    if !ok || !loadProgram(native).labInvoice { t.Fatal("standalone did not activate") }
    p,_,err:=readCompact(os.Getenv("BEE_INVOICE_HIVE"))
    if err!=nil || p==nil || !p.labInvoice { t.Fatal("Hive did not activate",err) }
    stmt:=&expr{Op:"summarize",Operands:[]*expr{{Op:"name",Value:"rows"}}}
    m:=machine{global:(&scope{}).child(),labInvoice:true}
    item:=newObject()
    item.set("amount_cents",big.NewInt(17))
    item.set("status","settled")
    m.global.values["rows"]=[]any{item}
    got:=m.eval(stmt,m.global).(*object) // No interpreter summary metadata: must run generated code.
    if got.data["settled_cents"].(*big.Int).Cmp(big.NewInt(17))!=0 { t.Fatal(got) }
    item.set("amount_cents",new(big.Int).Lsh(big.NewInt(1),80))
    if _,ok:=invoiceKernel([]any{item}); ok { t.Fatal("wide input did not request fallback") }
    if _,ok:=compiledInvoice([]invoiceEntry{{9223372036854775807,"settled"},{1,"settled"}}); ok {
        t.Fatal("native sum overflow did not request fallback")
    }
}
''',encoding="utf-8")
    subprocess.run(["go","test","-buildvcs=false","-run","^TestInvoiceLabMustBeExplicitlySelected$","."],
                   cwd=vm,check=True,timeout=120,env={**os.environ,"BEE_INVOICE_COMB":str(comb),
                       "BEE_INVOICE_NATIVE":str(executable),"BEE_INVOICE_HIVE":str(hive)})

def oracle(rows):
    out={"rows":len(rows),"settled_count":0,"settled_cents":0,"pending_count":0,"pending_cents":0}
    for r in rows:
        key=r["status"]
        out[key+"_count"]+=1
        out[key+"_cents"]+=r["amount_cents"]
    return out

def compare(engine, source, rust, pairs, output):
    if hashlib.sha256(source.read_bytes()).hexdigest()!=SOURCE:
        raise ValueError("use the fixed rollup-summary.bee from the invoice trial")
    with tempfile.TemporaryDirectory() as work:
        w=Path(work)
        root=w
        meter=w/"meter"
        subprocess.run(["cc","-O2",HERE/"resource_meter.c","-o",meter],check=True)
        vm,comb=prepare(engine,root,source)
        author=w/"source.bee"
        author.write_bytes(source.read_bytes())
        arms={"rust":[rust]}
        for name in ("base","aot"):
            reader=root/f"bvm-{name}"
            for kind in ("native","hive"):
                artifact=w/f"{name}.{kind}"
                before=perf_counter_ns()
                subprocess.run([reader,"build",author,"--edition","0.38","--target",kind,"-o",artifact],check=True)
                print("build",name,kind,round((perf_counter_ns()-before)/1e6,2),artifact.stat().st_size,flush=True)
                arms[f"{name}/{kind}"]=[artifact] if kind=="native" else [reader,"run",artifact]
        assert (w/"base.hive").read_bytes()==(w/"aot.hive").read_bytes()
        print("unchanged Hive",hashlib.sha256((w/"aot.hive").read_bytes()).hexdigest(),flush=True)
        probe(vm,root,comb,w/"aot.native",w/"aot.hive")
        author.unlink()
        def run(arm,source,want,cache,metrics=False):
            stat=w/"metrics.txt"
            cmd=arms[arm]
            if metrics:
                cmd=[meter,stat,*cmd]
            before=perf_counter_ns()
            q=subprocess.run(cmd,input=source,capture_output=True,timeout=30,cwd=w,
                env={"PATH":"","HOME":work,"BPACK_CACHE":str(w/cache)})
            ms=(perf_counter_ns()-before)/1e6
            if want is None:
                assert q.returncode==1 and not q.stdout and q.stderr,(arm,q)
            else:
                assert q.returncode==0 and not q.stderr and json.loads(q.stdout)==want,(arm,q)
            return tuple(map(float,stat.read_text().split())) if metrics else ms
        def encoded(items):
            return json.dumps(items,separators=(",",":")).encode()
        records=[]
        for i in range(25000):
            keys = {"amount_cents":(i*98999+17)%10**12,"status":"pending" if i%4==0 else "settled"}
            if i%4==0:
                keys = dict(reversed(list(keys.items())))
            records.append(keys)
        valid = [[],[{"amount_cents":10**12,"status":"settled"},{"amount_cents":250,"status":"pending"}],records]
        invalid = [b"[",b"[] []",b'[{"amount_cents":"1","status":"settled"}]',
            b'[{"amount_cents":-1,"status":"settled"}]',b'[{"amount_cents":1,"status":"unknown"}]',
            b'[{"amount_cents":1000000000001,"status":"settled"}]',
            b'[{"amount_cents":1.5,"status":"settled"}]',b'[{"status":"settled"}]']
        for arm in arms:
            for lst in valid:
                run(arm,encoded(lst),oracle(lst),"verification")
            for bad in invalid:
                run(arm,bad,None,"verification")
            if arm!="rust":
                # The frozen Bee artifact accepts the last appearance of this key; no cross-language claim here.
                run(arm,b'[{"amount_cents":1,"amount_cents":7,"status":"settled"}]',
                    oracle([{"amount_cents":7,"status":"settled"}]),"verification")
                run(arm,b'[{"amount_cents":1000000000000000000000000000000000,"status":"settled"}]',None,"verification")
        samples={}
        rng=random.Random(243)
        for label,lst in (("empty",[]),("small",records[:64]),("25000",records)):
            data=encoded(lst)
            exact=oracle(lst)
            samples[label]=[]
            for i in range(pairs):
                order=list(arms)
                rng.shuffle(order)
                samples[label].append({name:run(name,data,exact,f"{label}-{name.replace('/','_')}-{i}",True) for name in order})
            print(label,{key:[round(statistics.median(x[key][j] for x in samples[label]),2) for j in (0,1)]
                        for key in arms},flush=True)
        if output:
            output.write_text(json.dumps(samples,indent=2)+"\n",encoding="utf-8")

if __name__=="__main__":
    cli=argparse.ArgumentParser(description="Reproduce the offline invoice reducer AOT lab.")
    cli.add_argument("engine_repo",type=Path)
    cli.add_argument("invoice_source",type=Path)
    cli.add_argument("rust_comparator",type=Path)
    cli.add_argument("--pairs",type=int,default=9)
    cli.add_argument("--json",type=Path)
    opts=cli.parse_args()
    if sys.platform!="linux" or opts.pairs<1:
        cli.error("Linux and a positive pair count are required")
    compare(opts.engine_repo.resolve(strict=True),opts.invoice_source.resolve(strict=True),
            opts.rust_comparator.resolve(strict=True),opts.pairs,opts.json)
