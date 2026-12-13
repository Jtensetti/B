// Package rowlanes evaluates independent, equally sized numeric grids in parallel.
package rowlanes

// Width is the number of independent grids in a batch.
const Width = 16

// Vector holds one position from each sequence or one cell from each grid.
type Vector [Width]byte

// Rule combines the upper and left neighbours with a diagonal whose increment
// is selected by comparing the current pair of symbols. The edges start at
// zero and advance by Top across the first row and Side down the first column.
type Rule struct {
	Up, Left, Equal, Different, Top, Side byte
	Max                                   bool
}

// Apply returns the bottom-right cells. For each lane, x indexes the rows and
// y the columns. The caller must prove that every edge and candidate fits in a
// byte, and supply at least len(y)+1 scratch vectors disjoint from both inputs.
func Apply(x, y []Vector, rule Rule, work []Vector) Vector {
	if len(work) <= len(y) {
		panic("rowlanes: short work buffer")
	}
	scan(x, y, &rule, work)
	return work[len(y)]
}
