package main

import (
	"strconv"
	"strings"
)

// Distinguish invalid surrogate escapes from intentional U+FFFD before the
// decoder normalizes strings. Check the original text so duplicate keys
// cannot hide an invalid escape. The JSON parser still validates syntax.
func jsonScalarEscapes(text string) bool {
	if !strings.Contains(text, "\\u") {
		return true
	}
	for i := strings.IndexByte(text, '\\'); i >= 0; i = strings.IndexByte(text, '\\') {
		text = text[i:]
		if len(text) < 2 {
			break
		}
		if text[1] == 'u' && len(text) >= 6 {
			code, err := strconv.ParseUint(text[2:6], 16, 16)
			if err == nil {
				switch {
				case code >= 0xDC00 && code <= 0xDFFF:
					return false
				case code >= 0xD800 && code <= 0xDBFF:
					if len(text) < 12 || text[6:8] != "\\u" {
						return false
					}
					next, err := strconv.ParseUint(text[8:12], 16, 16)
					if err != nil || next < 0xDC00 || next > 0xDFFF {
						return false
					}
					text = text[12:]
					continue
				}
				text = text[6:]
				continue
			}
		}
		text = text[2:]
	}
	return true
}
