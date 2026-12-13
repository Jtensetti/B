//go:build !purego

package rowlanes

//go:noescape
func scan(x, y []Vector, rule *Rule, work []Vector)
