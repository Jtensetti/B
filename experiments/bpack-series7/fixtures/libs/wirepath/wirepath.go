// Package wirepath measures the transmitted lengths of escaped path components.
package wirepath

import "net/url"

func EncodedSize(n int) int {
	parts := []string{"north road", "a/b", "café", "100%", "log-7_1"}
	size := 0
	for i := 0; i < n; i++ {
		size += len(url.PathEscape(parts[(3*i+2)%len(parts)]))
	}
	return size
}
