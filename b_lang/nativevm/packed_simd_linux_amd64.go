//go:build bee_native_cabi && cgo

package main

/*
#include <stdint.h>
#include <immintrin.h>

typedef struct { int64_t total, count, sum; } bee_stats;

static int bee_vector_support(void) {
    return __builtin_cpu_supports("avx512f") && __builtin_cpu_supports("popcnt");
}

// The Go planner bounds every subset sum before entering this function.
// An explicit target keeps the rest of the binary portable.
__attribute__((target("avx512f,popcnt")))
static bee_stats bee_reduce_words(const int64_t *a, size_t n, int64_t limit, int equal) {
    __m512i bound = _mm512_set1_epi64(limit);
    // Independent lanes avoid a loop-carried dependency on every load.
    // Keep comparison counts in vector registers until the final fold.
    __m512i zero = _mm512_setzero_si512(), one = _mm512_set1_epi64(1);
    __m512i totals[4] = {zero,zero,zero,zero};
    __m512i matches[4] = {zero,zero,zero,zero};
    __m512i counts[4] = {zero,zero,zero,zero};
    size_t i = 0;
    for (; i+32 <= n; i+=32) {
        #pragma GCC unroll 4
        for (int j=0; j<4; j++) {
            __m512i v = _mm512_loadu_si512(a+i+j*8);
            __mmask8 hit = equal ? _mm512_cmpeq_epi64_mask(v, bound) : _mm512_cmplt_epi64_mask(v, bound);
            totals[j] = _mm512_add_epi64(totals[j], v);
            matches[j] = _mm512_mask_add_epi64(matches[j], hit, matches[j], v);
            counts[j] = _mm512_mask_add_epi64(counts[j], hit, counts[j], one);
        }
    }
    for (int j=2; j>0; j/=2) {
        for (int k=0; k<j; ++k) {
            totals[k] = _mm512_add_epi64(totals[k], totals[k+j]);
            matches[k] = _mm512_add_epi64(matches[k], matches[k+j]);
            counts[k] = _mm512_add_epi64(counts[k], counts[k+j]);
        }
    }
    __m512i all = totals[0], selected = matches[0];
    int64_t count = _mm512_reduce_add_epi64(counts[0]);
    for (; i+8 <= n; i+=8) {
        __m512i v = _mm512_loadu_si512(a+i);
        __mmask8 hit = equal ? _mm512_cmpeq_epi64_mask(v, bound) : _mm512_cmplt_epi64_mask(v, bound);
        all = _mm512_add_epi64(all, v);
        selected = _mm512_mask_add_epi64(selected, hit, selected, v);
        count += __builtin_popcount(hit);
    }
    bee_stats result = {_mm512_reduce_add_epi64(all), count, _mm512_reduce_add_epi64(selected)};
    for (; i<n; ++i) {
        result.total += a[i];
        if (equal ? a[i]==limit : a[i]<limit) {
            result.count++;
            result.sum += a[i];
        }
    }
    return result;
}
*/
import "C"
import "unsafe"

func init() {
	if C.bee_vector_support() != 0 {
		reduceInts = vectorStats
		orderWords = vectorOrder
	}
}

func vectorStats(data []int64, bound int64, equal bool) intStats {
	if len(data) < 128 {
		return scalarStats(data, bound, equal)
	}
	var eq C.int
	if equal {
		eq = 1
	}
	result := C.bee_reduce_words((*C.int64_t)(unsafe.Pointer(&data[0])), C.size_t(len(data)), C.int64_t(bound), eq)
	return intStats{int64(result.total), int64(result.count), int64(result.sum)}
}
