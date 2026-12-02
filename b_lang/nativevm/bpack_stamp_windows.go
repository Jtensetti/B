package main

import (
	"encoding/binary"
	"errors"
	"os"
	"path"
	"path/filepath"
	"runtime"
	"syscall"
	"unicode/utf16"
	"unsafe"
)

// The attributes os.Lstat reports on Windows omit the change time, so a
// rewritten file with restored timestamps would look unchanged. Full
// validation therefore rehashes cached files on Windows, and the launch
// record reads the current identity and timestamps through open file handles.
func cacheStamp(info os.FileInfo) fileStamp { return fileStamp{} }

var getFileInformationByHandleEx = syscall.NewLazyDLL("kernel32.dll").NewProc("GetFileInformationByHandleEx")

const (
	fileBasicInfo              = 0
	fileIDBothDirectoryInfo    = 10
	fileIDBothDirectoryRestart = 11
	errorNoMoreFiles           = syscall.Errno(18)
)

func openForStamp(name string, directory bool) (syscall.Handle, error) {
	p, err := syscall.UTF16PtrFromString(name)
	if err != nil {
		return 0, err
	}
	access := uint32(0x80) // FILE_READ_ATTRIBUTES
	if directory {
		access |= 0x1 // FILE_LIST_DIRECTORY
	}
	return syscall.CreateFile(p, access, syscall.FILE_SHARE_READ|syscall.FILE_SHARE_WRITE|syscall.FILE_SHARE_DELETE,
		nil, syscall.OPEN_EXISTING, syscall.FILE_FLAG_BACKUP_SEMANTICS|0x00200000 /* OPEN_REPARSE_POINT */, 0)
}

// Directory name enumeration is authoritative for membership, but NTFS may
// report stale timestamps and sizes for a particular hard link.
func directoryEntries(dir string, buf []byte) (fileStamp, map[string]uint32, error) {
	h, err := openForStamp(dir, true)
	if err != nil {
		return fileStamp{}, nil, err
	}
	defer syscall.CloseHandle(h)
	var info syscall.ByHandleFileInformation
	if err := syscall.GetFileInformationByHandle(h, &info); err != nil {
		return fileStamp{}, nil, err
	}
	if info.FileAttributes&(syscall.FILE_ATTRIBUTE_DIRECTORY|syscall.FILE_ATTRIBUTE_REPARSE_POINT) != syscall.FILE_ATTRIBUTE_DIRECTORY {
		return fileStamp{}, nil, errors.New("cached path is not a plain directory")
	}
	// The contents of each directory are compared by exact name and type.
	identity := fileStamp{uint64(info.VolumeSerialNumber), uint64(info.FileIndexHigh), uint64(info.FileIndexLow), syscall.FILE_ATTRIBUTE_DIRECTORY}
	entries := map[string]uint32{}
	class := uintptr(fileIDBothDirectoryRestart)
	for {
		r, _, callErr := getFileInformationByHandleEx.Call(uintptr(h), class, uintptr(unsafe.Pointer(&buf[0])), uintptr(len(buf)))
		class = fileIDBothDirectoryInfo
		if r == 0 {
			if callErr == errorNoMoreFiles {
				return identity, entries, nil
			}
			return fileStamp{}, nil, callErr
		}
		for offset := 0; ; {
			e := buf[offset:]
			nameLength := int(binary.LittleEndian.Uint32(e[60:]))
			units := make([]uint16, nameLength/2)
			for i := range units {
				units[i] = binary.LittleEndian.Uint16(e[104+2*i:])
			}
			name := string(utf16.Decode(units))
			if name != "." && name != ".." {
				entries[name] = binary.LittleEndian.Uint32(e[56:])
			}
			next := int(binary.LittleEndian.Uint32(e[0:]))
			if next == 0 {
				break
			}
			offset += next
		}
	}
}

// treeStamps returns the stamp of each slash path below root. It fails when a
// path is missing or a listed directory holds anything else.
func treeStamps(root string, paths []string) ([]fileStamp, error) {
	indices := make(map[string]int, len(paths))
	children := map[string]int{".": 0}
	for i, p := range paths {
		if _, exists := indices[p]; exists {
			return nil, errors.New("duplicate cached path")
		}
		indices[p] = i
		if p != "." {
			children[path.Dir(p)]++
		}
	}
	stamps := make([]fileStamp, len(paths))
	files := make([]int, 0, len(paths))
	buf := make([]byte, 64<<10)
	for dir, count := range children {
		index, ok := indices[dir]
		if !ok {
			return nil, errors.New("missing cached directory")
		}
		identity, entries, err := directoryEntries(filepath.Join(root, filepath.FromSlash(dir)), buf)
		if err != nil {
			return nil, err
		}
		if len(entries) != count {
			return nil, errors.New("cached directory changed")
		}
		stamps[index] = identity
		for name, attributes := range entries {
			p := path.Join(dir, name)
			i, listed := indices[p]
			_, directoryExpected := children[p]
			isDirectory := attributes&syscall.FILE_ATTRIBUTE_DIRECTORY != 0
			if !listed || isDirectory != directoryExpected || attributes&syscall.FILE_ATTRIBUTE_REPARSE_POINT != 0 {
				return nil, errors.New("unexpected cached entry")
			}
			if !isDirectory {
				files = append(files, i)
			}
		}
	}
	// The handle is authoritative for hard-link metadata. Each worker writes
	// only the slots it owns and closes each handle before opening the next.
	workers := min(runtime.GOMAXPROCS(0), 8, 1+len(files)/64)
	done := make(chan error, workers)
	for w := 0; w < workers; w++ {
		go func(start int) {
			for n := start; n < len(files); n += workers {
				i := files[n]
				stamp, _, err := archiveStamp(filepath.Join(root, filepath.FromSlash(paths[i])))
				if err != nil {
					done <- err
					return
				}
				stamps[i] = stamp
			}
			done <- nil
		}(w)
	}
	var problem error
	for w := 0; w < workers; w++ {
		if err := <-done; err != nil && problem == nil {
			problem = err
		}
	}
	return stamps, problem
}

// archiveStamp reads the live file identity, change time, write time and size.
func archiveStamp(name string) (fileStamp, int64, error) {
	h, err := openForStamp(name, false)
	if err != nil {
		return fileStamp{}, 0, err
	}
	defer syscall.CloseHandle(h)
	return archiveHandleStamp(h)
}

func openedArchiveStamp(file *os.File, _ os.FileInfo) fileStamp {
	stamp, _, _ := archiveHandleStamp(syscall.Handle(file.Fd()))
	runtime.KeepAlive(file)
	return stamp
}

func archiveHandleStamp(h syscall.Handle) (fileStamp, int64, error) {
	var basic [40]byte // FILE_BASIC_INFO
	r, _, callErr := getFileInformationByHandleEx.Call(uintptr(h), fileBasicInfo, uintptr(unsafe.Pointer(&basic[0])), uintptr(len(basic)))
	if r == 0 {
		return fileStamp{}, 0, callErr
	}
	var info syscall.ByHandleFileInformation
	if err := syscall.GetFileInformationByHandle(h, &info); err != nil {
		return fileStamp{}, 0, err
	}
	if info.FileAttributes&(syscall.FILE_ATTRIBUTE_DIRECTORY|syscall.FILE_ATTRIBUTE_REPARSE_POINT) != 0 {
		return fileStamp{}, 0, errors.New("not a plain file")
	}
	size := int64(info.FileSizeHigh)<<32 | int64(info.FileSizeLow)
	return fileStamp{
		uint64(info.VolumeSerialNumber)<<32 | uint64(info.FileIndexHigh),
		uint64(info.FileIndexLow),
		binary.LittleEndian.Uint64(basic[24:]), // ChangeTime
		binary.LittleEndian.Uint64(basic[16:]), // LastWriteTime
	}, size, nil
}
