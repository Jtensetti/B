//go:build bee_native_cabi && cgo

package main

/*
#include <stdint.h>
#include <immintrin.h>
#include <string.h>

typedef struct { int64_t rows, starts, ends; } bee_edges;
static int bee_has_byte_vectors(void) { return __builtin_cpu_supports("avx2"); }

// Read exactly the requested span. Overlapping fixed-size comparisons
// avoid a library call for short literals without padding or overreads.
static inline int bee_edge_equal(const char *a, const char *b, size_t n) {
    if (n >= 8 && n <= 16)
        return (memcmp(a,b,8)==0) & (memcmp(a+n-8,b+n-8,8)==0);
    if (n >= 4 && n < 8)
        return (memcmp(a,b,4)==0) & (memcmp(a+n-4,b+n-4,4)==0);
    return memcmp(a,b,n)==0;
}

static inline void bee_count_edges(bee_edges *r,
        const char *row, size_t width, const char *prefix, size_t np, const char *suffix, size_t ns) {
    r->rows++;
    if (np && width >= np) r->starts += bee_edge_equal(row, prefix, np);
    if (ns && width >= ns) r->ends += bee_edge_equal(row + (width - ns), suffix, ns);
}

__attribute__((target("avx2")))
static bee_edges bee_segment_counts(const char *text, size_t n, unsigned char sep,
        const char *prefix, size_t np, const char *suffix, size_t ns) {
    bee_edges r = {0,0,0};
    size_t i=0, start=0;
    const __m256i marker = _mm256_set1_epi8(sep);
    for (; i+32<=n; i+=32) {
        __m256i chunk = _mm256_loadu_si256((const __m256i *)(text+i));
        unsigned mask = (unsigned)_mm256_movemask_epi8(_mm256_cmpeq_epi8(marker, chunk));
        while (mask) {
            size_t end = i + __builtin_ctz(mask);
            bee_count_edges(&r, text+start, end-start, prefix, np, suffix, ns);
            start = end+1;
            mask &= mask-1;
        }
    }
    for (;i<n;i++) {
        if ((unsigned char)text[i]!=sep) continue;
        bee_count_edges(&r,text+start,i-start,prefix,np,suffix,ns);
        start=i+1;
    }
    bee_count_edges(&r,text+start,n-start,prefix,np,suffix,ns);
    return r;
}
*/
import "C"
import "unsafe"

func init() {
	if C.bee_has_byte_vectors() != 0 {
		countTextEdges = vectorTextEdges
	}
}

func vectorTextEdges(text string, sep byte, prefix, suffix string) (int64, int64, int64) {
	ptr := func(v string) *C.char { return (*C.char)(unsafe.Pointer(unsafe.StringData(v))) }
	r := C.bee_segment_counts(ptr(text), C.size_t(len(text)), C.uchar(sep), ptr(prefix), C.size_t(len(prefix)), ptr(suffix), C.size_t(len(suffix)))
	return int64(r.rows), int64(r.starts), int64(r.ends)
}
