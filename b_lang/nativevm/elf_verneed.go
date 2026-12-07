package main

import (
	"bytes"
	"debug/elf"
	"encoding/binary"
	"errors"
	"strings"
)

// The loader enforces non-weak version requirements even when an individual
// imported symbol was declared weak. ImportedSymbols omits those symbols.
// Read the ELF version-needs metadata itself using the Go 1.22 reader API.
func mandatoryELFVersions(f *elf.File) ([]string, error) {
	section := f.SectionByType(elf.SHT_GNU_VERNEED)
	declared, err := f.DynValue(elf.DT_VERNEEDNUM)
	if err != nil {
		return nil, err
	}
	if section == nil {
		if len(declared) > 0 && declared[0] != 0 {
			return nil, errors.New("missing declared ELF version requirements")
		}
		return nil, nil
	}
	const limit = 16 << 20
	if section.Size > limit || uint64(section.Link) >= uint64(len(f.Sections)) {
		return nil, errors.New("invalid ELF version needs metadata")
	}
	stringsSection := f.Sections[section.Link]
	if stringsSection.Type != elf.SHT_STRTAB || stringsSection.Size > limit {
		return nil, errors.New("invalid ELF version strings")
	}
	data, err := section.Data()
	if err != nil {
		return nil, err
	}
	names, err := stringsSection.Data()
	if err != nil {
		return nil, err
	}
	versions, records, err := takeMandatoryELFVersions(f.ByteOrder, data, names)
	if err != nil {
		return nil, err
	}
	if len(declared) > 1 || len(declared) == 1 && declared[0] != uint64(records) {
		return nil, errors.New("ELF version requirements do not match dynamic count")
	}
	return versions, nil
}

func takeMandatoryELFVersions(order binary.ByteOrder, data, names []byte) ([]string, int, error) {
	const recordSize, versionWeak = 16, 2
	var out []string
	var records int
	bad := errors.New("invalid ELF version needs record")
	size := uint64(len(data))
	budget := size / recordSize
	word := func(pos uint64) uint64 { return uint64(order.Uint32(data[pos : pos+4])) }
	for pos := uint64(0); ; {
		if budget == 0 || pos+recordSize > size || order.Uint16(data[pos:pos+2]) != 1 {
			return nil, 0, bad
		}
		budget--
		records++
		count := int(order.Uint16(data[pos+2 : pos+4]))
		aux := word(pos + 8)
		if count != 0 && aux < recordSize {
			return nil, 0, bad
		}
		p := pos + aux
		for i := 0; i < count; i++ {
			if budget == 0 || p+recordSize > size {
				return nil, 0, bad
			}
			budget--
			flags := order.Uint16(data[p+4 : p+6])
			index := word(p + 8)
			if index >= uint64(len(names)) {
				return nil, 0, bad
			}
			n := bytes.IndexByte(names[index:min(index+256, uint64(len(names)))], 0)
			if n <= 0 {
				return nil, 0, bad
			}
			if flags&versionWeak == 0 {
				name := string(names[index : index+uint64(n)])
				if strings.HasPrefix(name, "GLIBC_") {
					out = append(out, name)
				}
			}
			next := word(p + 12)
			if i+1 == count {
				if next != 0 {
					return nil, 0, bad
				}
			} else if next < recordSize {
				return nil, 0, bad
			}
			p += next
		}
		next := word(pos + 12)
		if next == 0 {
			return out, records, nil
		}
		if next < recordSize {
			return nil, 0, bad
		}
		pos += next
	}
}
