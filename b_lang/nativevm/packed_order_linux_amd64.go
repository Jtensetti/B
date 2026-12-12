//go:build bee_native_cabi && cgo

package main

/*
#include <stdint.h>
#include <immintrin.h>

#define BEE_AVX __attribute__((target("avx512f,popcnt")))

// Each lane compares with its XOR neighbour. Bits select the larger
// element of each pair. The last three stages merge a bitonic octet.
BEE_AVX static inline __m512i bee_stage(__m512i x, int distance, __mmask8 high) {
    __m512i y = distance==1 ? _mm512_permutex_epi64(x,0xb1)
              : distance==2 ? _mm512_permutex_epi64(x,0x4e)
                            : _mm512_shuffle_i64x2(x,x,0x4e);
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

BEE_AVX static inline __m512i bee_reverse8(__m512i x) {
    return _mm512_permutexvar_epi64(_mm512_setr_epi64(7,6,5,4,3,2,1,0),x);
}

BEE_AVX static inline void bee_merge16(__m512i *a, __m512i *b) {
    __m512i low = _mm512_min_epi64(*a,*b), high = _mm512_max_epi64(*a,*b);
    *a = bee_merge8(low);
    *b = bee_merge8(high);
}

// Complete ordering network for up to four vectors. All data is in
// registers before any store so src and out may be the same slice.
BEE_AVX static inline void bee_leaf(const int64_t *src, int64_t *out, size_t n) {
    __m512i pad = _mm512_set1_epi64(INT64_MAX);
    __mmask8 tail = (1u<<((n-1)%8+1))-1;
    if (n <= 8) {
        __m512i a = bee_sort8(_mm512_mask_loadu_epi64(pad,tail,src));
        _mm512_mask_storeu_epi64(out,tail,a);
        return;
    }
    __m512i a = bee_sort8(_mm512_loadu_si512(src));
    if (n <= 16) {
        __m512i b = bee_reverse8(bee_sort8(_mm512_mask_loadu_epi64(pad,tail,src+8)));
        bee_merge16(&a,&b);
        _mm512_storeu_si512(out,a);
        _mm512_mask_storeu_epi64(out+8,tail,b);
        return;
    }
    __mmask8 mc = n<=24 ? tail : 255, md = n<=24 ? 0 : tail;
    __m512i b = bee_reverse8(bee_sort8(_mm512_loadu_si512(src+8)));
    __m512i c = bee_sort8(_mm512_mask_loadu_epi64(pad,mc,src+16));
    __m512i d = md ? bee_reverse8(bee_sort8(_mm512_mask_loadu_epi64(pad,md,src+24))) : pad;
    bee_merge16(&a,&b);
    bee_merge16(&c,&d);
    // Reverse the upper run to form one bitonic sequence, split at
    // distance sixteen and finish each resulting half independently.
    __m512i first = bee_reverse8(d), second = bee_reverse8(c);
    c = _mm512_max_epi64(a,first);
    d = _mm512_max_epi64(b,second);
    a = _mm512_min_epi64(a,first);
    b = _mm512_min_epi64(b,second);
    bee_merge16(&a,&b);
    bee_merge16(&c,&d);
    _mm512_storeu_si512(out,a);
    _mm512_storeu_si512(out+8,b);
    _mm512_mask_storeu_epi64(out+16,mc,c);
    if (md) _mm512_mask_storeu_epi64(out+24,md,d);
}

BEE_AVX static inline void bee_scatter(int64_t *dst, size_t *left, size_t *right,
                                      __m512i x, __m512i bound, unsigned n) {
    __mmask8 valid = (1u<<n)-1;
    __mmask8 lt = _mm512_mask_cmplt_epi64_mask(valid,x,bound);
    unsigned count = __builtin_popcount(lt);
    *right -= n-count;
    _mm512_mask_compressstoreu_epi64(dst+*left,lt,x);
    _mm512_mask_compressstoreu_epi64(dst+*right,valid^lt,x);
    *left += count;
}

// Reserve both ends before partitioning. While unread input is [i,j),
// the two gaps i-left and right-j total twice the reserved block size.
// Read a block on the smaller gap's side before any stores so even
// one-sided scatters cannot overwrite input. The first pass reads the
// immutable source; descendants work in place.
BEE_AVX static size_t bee_split(const int64_t *src, int64_t *dst, size_t n, int64_t pivot) {
    __m512i bound = _mm512_set1_epi64(pivot);
    __m512i a = _mm512_loadu_si512(src), b = _mm512_loadu_si512(src+8);
    __m512i c = _mm512_loadu_si512(src+n-16), d = _mm512_loadu_si512(src+n-8);
    size_t i=16, j=n-16, left=0, right=n;
    __m512i e=bound, f=bound, g=bound, h=bound;
    if (n >= 128) {
        e = _mm512_loadu_si512(src+16);
        f = _mm512_loadu_si512(src+24);
        g = _mm512_loadu_si512(src+n-32);
        h = _mm512_loadu_si512(src+n-24);
        i+=16;
        j-=16;
        while (j-i >= 32) {
            size_t k;
            if (i-left<32) { k=i; i+=32; }
            else { j-=32; k=j; }
            __m512i w = _mm512_loadu_si512(src+k), x = _mm512_loadu_si512(src+k+8);
            __m512i y = _mm512_loadu_si512(src+k+16), z = _mm512_loadu_si512(src+k+24);
            bee_scatter(dst,&left,&right,w,bound,8);
            bee_scatter(dst,&left,&right,x,bound,8);
            bee_scatter(dst,&left,&right,y,bound,8);
            bee_scatter(dst,&left,&right,z,bound,8);
        }
    }
    while (j-i >= 16) {
        size_t k;
        if (i-left<16) { k=i; i+=16; }
        else { j-=16; k=j; }
        __m512i x = _mm512_loadu_si512(src+k), y = _mm512_loadu_si512(src+k+8);
        bee_scatter(dst,&left,&right,x,bound,8);
        bee_scatter(dst,&left,&right,y,bound,8);
    }
    // Read the entire remainder before either write.
    if (i!=j) {
        unsigned lo = j-i<8 ? j-i : 8, hi = j-i-lo;
        __m512i x = _mm512_maskz_loadu_epi64((1u<<lo)-1,src+i);
        __m512i y = _mm512_maskz_loadu_epi64((1u<<hi)-1,src+i+8);
        bee_scatter(dst,&left,&right,x,bound,lo);
        if (hi) bee_scatter(dst,&left,&right,y,bound,hi);
    }
    bee_scatter(dst,&left,&right,a,bound,8);
    bee_scatter(dst,&left,&right,b,bound,8);
    bee_scatter(dst,&left,&right,c,bound,8);
    bee_scatter(dst,&left,&right,d,bound,8);
    if (n >= 128) {
        bee_scatter(dst,&left,&right,e,bound,8);
        bee_scatter(dst,&left,&right,f,bound,8);
        bee_scatter(dst,&left,&right,g,bound,8);
        bee_scatter(dst,&left,&right,h,bound,8);
    }
    return left;
}

static inline int64_t bee_median3(int64_t a, int64_t b, int64_t c) {
    int64_t lo=a<b?a:b, hi=a>b?a:b;
    return c<lo ? lo : c>hi ? hi : c;
}

// For longer partitions sample three spaced triples. Endpoint-only
// sampling can repeatedly isolate one element on monotonic runs.
static inline int64_t bee_pivot(const int64_t *src, size_t n) {
    size_t mid=n/2, end=n-1;
    if (n < 256) return bee_median3(src[0],src[mid],src[end]);
    size_t s=n/8;
    return bee_median3(bee_median3(src[0],src[s],src[2*s]),
                       bee_median3(src[mid-s],src[mid],src[mid+s]),
                       bee_median3(src[end-2*s],src[end-s],src[end]));
}

BEE_AVX static int bee_partition(const int64_t *src, int64_t *dst, size_t n, unsigned depth) {
    if (n <= 32) {
        bee_leaf(src,dst,n);
        return 1;
    }
    if (!depth) return 0;
    int64_t pivot = bee_pivot(src,n);
    size_t left = bee_split(src,dst,n,pivot);
    if (!left) {
        // A degenerate root falls back to radix order. Inside a subtree
        // peel off a repeated minimum instead of restarting the whole sort.
        if (src!=dst) return 0;
        if (pivot==INT64_MAX) return 1;
        left = bee_split(dst,dst,n,pivot+1);
        return left==n || bee_partition(dst+left,dst+left,n-left,depth-1);
    }
    return bee_partition(dst,dst,left,depth-1) &&
           bee_partition(dst+left,dst+left,n-left,depth-1);
}
*/
import "C"
import "unsafe"

func vectorOrder(data []int64) []int64 {
	if len(data) == 0 {
		return []int64{}
	}
	result := make([]int64, len(data))
	a, b := (*C.int64_t)(unsafe.Pointer(&data[0])), (*C.int64_t)(unsafe.Pointer(&result[0]))
	if C.bee_partition(a, b, C.size_t(len(data)), 48) == 0 {
		return nil
	}
	return result
}

// A bounded partition can stop after partially ordering its destination.
// The caller owns every word, and completes such a permutation in Go.
func vectorOrderOwned(data []int64) bool {
	if len(data) < 2 {
		return true
	}
	ptr := (*C.int64_t)(unsafe.Pointer(&data[0]))
	return C.bee_partition(ptr, ptr, C.size_t(len(data)), 48) != 0
}
