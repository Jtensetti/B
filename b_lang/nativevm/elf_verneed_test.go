package main

import (
	"encoding/binary"
	"slices"
	"testing"
)

func TestELFLoaderRequirementsIgnoreOnlyWeakVersionFlags(t *testing.T) {
	names := []byte("\x00GLIBC_2.36\x00GLIBC_2.40\x00GLIBC_ABI_DT_RELR\x00other_1.2\x00")
	data := make([]byte, 16+4*16)
	order := binary.LittleEndian
	order.PutUint16(data[0:], 1) // current version-need format
	order.PutUint16(data[2:], 4)
	order.PutUint32(data[8:], 16)
	for i, index := range []uint32{1, 12, 23, 41} {
		offset := (i + 1) * 16
		order.PutUint32(data[offset+8:], index)
		if i != 3 {
			order.PutUint32(data[offset+12:], 16)
		}
	}
	order.PutUint16(data[32+4:], 2) // optional version, not an optional symbol
	got, count, err := takeMandatoryELFVersions(order, data, names)
	if err != nil || count != 1 || !slices.Equal(got, []string{"GLIBC_2.36", "GLIBC_ABI_DT_RELR"}) {
		t.Fatalf("got %v, %d, %v", got, count, err)
	}
	for i, bad := range [][]byte{data[:15], data[:len(data)-1], append([]byte(nil), data...)} {
		if i == 2 {
			order.PutUint32(bad[16+12:], 0) // broken auxiliary chain
		}
		if _, _, err := takeMandatoryELFVersions(order, bad, names); err == nil {
			t.Fatalf("accepted malformed record %d", i)
		}
	}
}
