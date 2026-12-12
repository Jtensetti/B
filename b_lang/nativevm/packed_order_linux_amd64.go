//go:build bee_native_cabi && cgo

package main

/*
#include <stdint.h>
#include <immintrin.h>

#define BEE_AVX __attribute__((target("avx512f,popcnt")))

// Each lane compares with its XOR neighbour. Bits select the larger
// element of each pair. The last three stages merge a bitonic octet.
BEE_AVX static inline __m512i bee_stage(__m512i x, int distance, __mmask8 high) {
    __m512i perm = _mm512_xor_si512(_mm512_setr_epi64(0,1,2,3,4,5,6,7), _mm512_set1_epi64(distance));
    __m512i y = _mm512_permutexvar_epi64(perm,x);
    return _mm512_mask_max_epi64(_mm512_min_epi64(x,y),high,x,y);
}

BEE_AVX static inline __m512i bee_merge8(__m512i x) {
    x = bee_stage(x,4,0xf0);
    x = bee_stage(x,2,0xcc);
    return bee_stage(x,1,0xaa);
}

BEE_AVX static inline __m512i bee_sort8(__m512i x) {
    x = bee_stage(x,1,0x66);
    x = bee_stage(x,2,0x3c);
    return bee_merge8(bee_stage(x,1,0x5a));
}

// Alternate disjoint buffers down the tree; every leaf writes to out.
// Abort to portable ordering of the untouched input on poor partitions.
BEE_AVX static int bee_partition(int64_t *src, int64_t *dst, int64_t *out,
                                 size_t n, unsigned depth) {
    if (n <= 16) {
        __mmask8 lo = n>=8 ? 255 : (1u<<n)-1;
        __m512i pad = _mm512_set1_epi64(INT64_MAX);
        __m512i a = bee_sort8(_mm512_mask_loadu_epi64(pad,lo,src));
        if (n>8) {
            __mmask8 hi = (1u<<(n-8))-1;
            __m512i b = bee_sort8(_mm512_mask_loadu_epi64(pad,hi,src+8));
            b = _mm512_permutexvar_epi64(_mm512_setr_epi64(7,6,5,4,3,2,1,0),b);
            _mm512_mask_storeu_epi64(out+8,hi,bee_merge8(_mm512_max_epi64(a,b)));
            a = bee_merge8(_mm512_min_epi64(a,b));
        }
        _mm512_mask_storeu_epi64(out,lo,a);
        return 1;
    }
    if (!depth) return 0;
    int64_t a=src[0], b=src[n/2], c=src[n-1];
    if (a>b) { int64_t t=a; a=b; b=t; }
    int64_t pivot = c<a ? a : c<b ? c : b;
    __m512i bound = _mm512_set1_epi64(pivot);
    size_t left=0, right=n;
    for (size_t i=0; i<n; i+=8) {
        __mmask8 valid = n-i>=8 ? 255 : (1u<<(n-i))-1;
        __m512i x = _mm512_maskz_loadu_epi64(valid,src+i);
        __mmask8 lt = _mm512_mask_cmplt_epi64_mask(valid,x,bound);
        __mmask8 ge = valid ^ lt;
        right -= __builtin_popcount(ge);
        _mm512_mask_compressstoreu_epi64(dst+left,lt,x);
        _mm512_mask_compressstoreu_epi64(dst+right,ge,x);
        left += __builtin_popcount(lt);
    }
    if (!left || left==n) return 0;
    return bee_partition(dst,src,out,left,depth-1) &&
           bee_partition(dst+left,src+left,out+left,n-left,depth-1);
}
*/
import "C"
import "unsafe"

func vectorOrder(data []int64) []int64 {
	if len(data) == 0 {
		return []int64{}
	}
	result := make([]int64, len(data))
	copy(result, data)
	work := make([]int64, len(data))
	a, b := (*C.int64_t)(unsafe.Pointer(&result[0])), (*C.int64_t)(unsafe.Pointer(&work[0]))
	if C.bee_partition(a, b, a, C.size_t(len(data)), 48) == 0 {
		return nil
	}
	return result
}
