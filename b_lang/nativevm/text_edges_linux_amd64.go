//go:build bee_native_cabi && cgo

package main

/*
#include <stdint.h>
#include <immintrin.h>
#include <string.h>

typedef struct { int64_t rows, starts, ends; } bee_edges;
static int bee_has_byte_vectors(void) { return __builtin_cpu_supports("avx2"); }

static inline void bee_count_edges(bee_edges *r,
        const char *row, size_t width, const char *prefix, size_t np, const char *suffix, size_t ns) {
    r->rows++;
    if (np && width >= np) r->starts += memcmp(row, prefix, np) == 0;
    if (ns && width >= ns) r->ends += memcmp(row + (width - ns), suffix, ns) == 0;
}

// A nonempty edge containing a separator cannot occur inside a segment.
// Once such literals are eliminated, a byte comparison at a delimiter is
// sufficient: a match cannot extend across the next (or prior) delimiter.
static inline void bee_scalar_boundaries(bee_edges *r,
        const char *text, size_t n, unsigned char sep, size_t from, size_t to,
        const char *prefix, size_t np, const char *suffix, size_t ns) {
    for (size_t i=from; i<to; ++i) {
        if ((unsigned char)text[i] != sep) continue;
        r->rows++;
        if (np && n-i-1 >= np) r->starts += memcmp(text+i+1, prefix, np) == 0;
        if (ns && i >= ns) r->ends += memcmp(text+i-ns, suffix, ns) == 0;
    }
}

__attribute__((target("avx512f,avx512bw,avx512vl,popcnt")))
static bee_edges bee_short_edges(const char *text, size_t n, unsigned char sep,
        const char *prefix, size_t np, const char *suffix, size_t ns) {
    bee_edges r = {1,0,0};
    if (np && memchr(prefix, sep, np)) np = 0;
    if (ns && memchr(suffix, sep, ns)) ns = 0;
    // The first prefix and final suffix have no adjacent separator.
    if (np) r.starts = memcmp(text, prefix, np) == 0;
    if (ns) r.ends = memcmp(text+n-ns, suffix, ns) == 0;
    const __mmask16 pm = (1u<<np)-1, sm = (1u<<ns)-1;
    const __m128i p = np ? _mm_maskz_loadu_epi8(pm,prefix) : _mm_setzero_si128();
    const __m128i s = ns ? _mm_maskz_loadu_epi8(sm,suffix) : _mm_setzero_si128();
    const __m512i first = _mm512_set1_epi8(np ? prefix[0] : 0);
    const __m512i last = _mm512_set1_epi8(ns ? suffix[ns-1] : 0);
    const __m512i marker = _mm512_set1_epi8(sep);

    // Keep 16 bytes on either side of every full block. Both the
    // neighbouring 64-byte windows and 16-byte probes are in bounds.
    size_t i=16;
    bee_scalar_boundaries(&r,text,n,sep,0,i,prefix,np,suffix,ns);
    for (; i+64<=n-16; i+=64) {
        uint64_t boundaries = _mm512_cmpeq_epi8_mask(marker,_mm512_loadu_si512(text+i));
        r.rows += __builtin_popcountll(boundaries);
        uint64_t candidates = 0;
        if (np) candidates = _mm512_mask_cmpeq_epi8_mask(boundaries, first, _mm512_loadu_si512(text+i+1));
        if (ns) candidates |= _mm512_mask_cmpeq_epi8_mask(boundaries, last, _mm512_loadu_si512(text+i-1));
        while (candidates) {
            const char *edge = text+i+__builtin_ctzll(candidates);
            if (np) r.starts += !_mm_mask_cmpneq_epi8_mask(pm, p, _mm_loadu_si128((const __m128i *)(edge+1)));
            if (ns) r.ends += !_mm_mask_cmpneq_epi8_mask(sm, s, _mm_loadu_si128((const __m128i *)(edge-ns)));
            candidates &= candidates-1;
        }
    }
    bee_scalar_boundaries(&r,text,n,sep,i,n,prefix,np,suffix,ns);
    return r;
}

__attribute__((target("avx2")))
static bee_edges bee_segment_counts(const char *text, size_t n, unsigned char sep,
        const char *prefix, size_t np, const char *suffix, size_t ns) {
    if (n>=96 && np<=16 && ns<=16 && __builtin_cpu_supports("avx512f") &&
        __builtin_cpu_supports("avx512bw") && __builtin_cpu_supports("avx512vl") &&
        __builtin_cpu_supports("popcnt")) {
        return bee_short_edges(text,n,sep,prefix,np,suffix,ns);
    }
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
