//go:build !purego

#include "textflag.h"
#include "go_asm.h"

// Only SSE2 (baseline amd64). MOVOU handles arbitrary slice alignment.
// Replicate a rule byte to all 16 lanes.
#define SPLAT(field, dst) \
	MOVBLZX field(R9), AX; \
	IMULL $0x01010101, AX; \
	MOVD AX, dst; \
	PSHUFL $0, dst, dst

// X6 is the row symbol. X7 is the previous diagonal, X8 the running
// left cell, X9 the old upper cell. X10 selects Different XOR (mask AND
// (Equal XOR Different)) and adds that cost to the diagonal. Specialise
// the two reductions once per batch, outside the dependency chain.
#define GRID(choose, row, cell, next) \
row: \
	MOVOU (SI), X6; \
	MOVOU (BX), X7; \
	MOVO X7, X8; \
	PADDB X5, X8; \
	MOVOU X8, (BX); \
	XORQ R8, R8; \
	TESTQ DX, DX; \
	JE next; \
cell: \
	MOVOU (DI)(R8*1), X10; \
	PCMPEQB X6, X10; \
	PAND X2, X10; \
	PXOR X3, X10; \
	PADDB X7, X10; \
	MOVOU 16(BX)(R8*1), X9; \
	MOVO X9, X7; \
	PADDB X0, X9; \
	choose X9, X10; \
	PADDB X1, X8; \
	choose X10, X8; \
	MOVOU X8, 16(BX)(R8*1); \
	ADDQ $16, R8; \
	CMPQ R8, DX; \
	JB cell; \
next: \
	ADDQ $16, SI; \
	DECQ CX; \
	JNE row; \
	RET

// func scan(x, y []Vector, rule *Rule, work []Vector)
TEXT ·scan(SB), NOSPLIT, $0-80
	MOVQ x_base+0(FP), SI
	MOVQ x_len+8(FP), CX
	MOVQ y_base+24(FP), DI
	MOVQ y_len+32(FP), DX
	SHLQ $4, DX
	MOVQ rule+48(FP), R9
	MOVQ work_base+56(FP), BX
	SPLAT(Rule_Top, X4)
	PXOR X8, X8
	XORQ R8, R8
top:
	MOVOU X8, (BX)(R8*1)
	CMPQ R8, DX
	JE start
	PADDB X4, X8
	ADDQ $16, R8
	JMP top
start:
	TESTQ CX, CX
	JE done
	SPLAT(Rule_Side, X5)
	SPLAT(Rule_Up, X0)
	SPLAT(Rule_Left, X1)
	SPLAT(Rule_Equal, X2)
	SPLAT(Rule_Different, X3)
	PXOR X3, X2
	CMPB Rule_Max(R9), $0
	JNE maxRow
	GRID(PMINUB, minRow, minCell, minNext)
	GRID(PMAXUB, maxRow, maxCell, maxNext)
done:
	RET
