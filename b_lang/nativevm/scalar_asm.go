package main

import (
	"fmt"
	"strings"
)

// compileScalarAssembly lowers the bounded scalar plan to Linux x86-64 System V
// assembly. Only integer/boolean parameters and literal Text results are allowed;
// no VM, runtime calls or dynamic compilation are needed in the generated code.
//
// int bee_scalar(const int64_t *args, size_t count, struct bee_scalar_result *out)
// out = { int64_t number; const char *text; size_t length; }. Returns 0 and
// leaves out untouched if the ABI arguments or exact scalar range do not fit.
func compileScalarAssembly(p *scalarPlan) (string, bool) {
	if p == nil {
		return "", false
	}
	for _, kind := range p.params {
		if kind != scalarInt && kind != scalarBool {
			return "", false
		}
	}
	textBytes := 0
	for _, ins := range p.code {
		if ins.op == loadScalar {
			textBytes += len(ins.val.s)
			if textBytes > 4096 {
				return "", false
			}
		}
	}
	depths, ok := scalarAssemblyDepths(p.code)
	if !ok {
		return "", false
	}
	var out, data strings.Builder
	emit := func(format string, args ...any) { fmt.Fprintf(&out, format+"\n", args...) }
	emit(".text\n.globl bee_scalar\n.type bee_scalar,@function\nbee_scalar:")
	emit("  cmpq $%d, %%rsi\n  jne .Lreject\n  testq %%rdx, %%rdx\n  jz .Lreject", len(p.params))
	if len(p.params) > 0 {
		emit("  testq %%rdi, %%rdi\n  jz .Lreject")
	}
	emit("  movabsq $%d, %%r8", scalarLimit)
	for i, kind := range p.params {
		emit("  movq %d(%%rdi), %%rax", i*8)
		if kind == scalarInt {
			emit("  addq %%r8, %%rax\n  js .Lreject")
		} else {
			// Unsigned comparison rejects negative values as well.
			emit("  cmpq $1, %%rax\n  ja .Lreject")
		}
	}
	slots := 0
	for _, depth := range depths {
		if depth > slots {
			slots = depth
		}
	}
	room := slots * 24
	emit("  subq $%d, %%rsp", room)
	target := map[int]bool{}
	for _, ins := range p.code {
		if ins.op == jumpScalar || ins.op == jumpIfFalse {
			target[ins.index] = true
		}
	}
	for pc := 0; pc < len(p.code); pc++ {
		ins := p.code[pc]
		emit(".Lpc%d:", pc)
		h := depths[pc]
		switch ins.op {
		case loadArg:
			emit("  movq %d(%%rdi), %%rax\n  movq %%rax, %d(%%rsp)", ins.index*8, h*24)
		case loadScalar:
			emit("  movabsq $%d, %%rax\n  movq %%rax, %d(%%rsp)", ins.val.n, h*24)
			if p.result == scalarText && ins.textLiteral {
				fmt.Fprintf(&data, ".Ltext%d:\n", pc)
				for _, b := range []byte(ins.val.s) {
					fmt.Fprintf(&data, "  .byte %d\n", b)
				}
				data.WriteString("  .byte 0\n")
				emit("  leaq .Ltext%d(%%rip), %%rax\n  movq %%rax, %d(%%rsp)\n  movq $%d, %d(%%rsp)",
					pc, h*24+8, len(ins.val.s), h*24+16)
			}
		case jumpIfFalse:
			emit("  cmpq $0, %d(%%rsp)\n  je .Lpc%d", (h-1)*24, ins.index)
		case jumpScalar:
			emit("  jmp .Lpc%d", ins.index)
		case notScalar:
			emit("  xorq $1, %d(%%rsp)", (h-1)*24)
		case negateScalar:
			emit("  movq %d(%%rsp), %%rax\n  negq %%rax", (h-1)*24)
			emit("  cmpq %%r8, %%rax\n  jge .Labort\n  movq %%rax, %d(%%rsp)", (h-1)*24)
		case addScalar, subScalar:
			inst := "addq"
			if ins.op == subScalar {
				inst = "subq"
			}
			emit("  movq %d(%%rsp), %%rax\n  %s %d(%%rsp), %%rax", (h-2)*24, inst, (h-1)*24)
			emit("  leaq (%%rax,%%r8), %%rcx\n  testq %%rcx, %%rcx\n  js .Labort\n  movq %%rax, %d(%%rsp)", (h-2)*24)
		default:
			emit("  movq %d(%%rsp), %%rax\n  cmpq %d(%%rsp), %%rax", (h-2)*24, (h-1)*24)
			cc := map[scalarOp][2]string{eqInt: {"sete", "jne"}, neqInt: {"setne", "je"}, ltInt: {"setl", "jge"}, leInt: {"setle", "jg"}, gtInt: {"setg", "jle"}, geInt: {"setge", "jl"}}[ins.op]
			if cc[0] == "" {
				return "", false
			}
			// Avoid writing a boolean just to immediately branch on it.
			// If another control-flow edge lands at that branch, keep it.
			if pc+1 < len(p.code) && p.code[pc+1].op == jumpIfFalse && !target[pc+1] {
				emit("  %s .Lpc%d", cc[1], p.code[pc+1].index)
				pc++
			} else {
				emit("  %s %%al\n  movzbq %%al, %%rax\n  movq %%rax, %d(%%rsp)", cc[0], (h-2)*24)
			}
		}
	}
	emit(".Lpc%d:", len(p.code))
	if p.result == scalarText {
		emit("  movq $0, (%%rdx)\n  movq 8(%%rsp), %%rax\n  movq %%rax, 8(%%rdx)\n  movq 16(%%rsp), %%rax\n  movq %%rax, 16(%%rdx)")
	} else {
		emit("  movq (%%rsp), %%rax\n  movq %%rax, (%%rdx)\n  movq $0, 8(%%rdx)\n  movq $0, 16(%%rdx)")
	}
	emit("  addq $%d, %%rsp\n  movl $1, %%eax\n  ret", room)
	emit(".Labort:\n  addq $%d, %%rsp\n.Lreject:\n  xorl %%eax, %%eax\n  ret", room)
	emit(".size bee_scalar, .-bee_scalar\n.section .rodata")
	out.WriteString(data.String())
	emit(".section .note.GNU-stack, \"\", @progbits")
	return out.String(), true
}

func scalarAssemblyDepths(code []scalarInstruction) ([]int, bool) {
	depth := make([]int, len(code)+1)
	for i := 1; i < len(depth); i++ {
		depth[i] = -1
	}
	join := func(from, to, d int) bool {
		if to <= from || to >= len(depth) || d < 0 || d > 18 || depth[to] >= 0 && depth[to] != d {
			return false
		}
		depth[to] = d
		return true
	}
	for i, ins := range code {
		d := depth[i]
		if d < 0 {
			return nil, false
		}
		switch ins.op {
		case loadArg, loadScalar:
			d++
		case negateScalar, notScalar:
			if d < 1 {
				return nil, false
			}
		case jumpIfFalse:
			d--
			if !join(i, ins.index, d) {
				return nil, false
			}
		case jumpScalar:
			if !join(i, ins.index, d) {
				return nil, false
			}
			continue
		case eqText, neqText:
			return nil, false
		default:
			if d < 2 {
				return nil, false
			}
			d--
		}
		if !join(i, i+1, d) {
			return nil, false
		}
	}
	return depth, depth[len(code)] == 1
}
