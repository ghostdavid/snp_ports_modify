// Package files centralizes the Windows identity and replacement checks used by all pages.
package files

import (
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"unicode/utf16"
	"unsafe"

	"golang.org/x/sys/windows"
)

type Stamp struct {
	Volume, High, Low, Links uint32
	Size, Modified, Changed  int64
}

func Handle(f *os.File) (Stamp, error) {
	var id windows.ByHandleFileInformation
	h := windows.Handle(f.Fd())
	if e := windows.GetFileInformationByHandle(h, &id); e != nil {
		return Stamp{}, e
	}
	var basic struct {
		Creation, Access, Write, Change int64
		Attr, Pad                       uint32
	}
	if e := windows.GetFileInformationByHandleEx(h, windows.FileBasicInfo, (*byte)(unsafe.Pointer(&basic)), uint32(unsafe.Sizeof(basic))); e != nil {
		return Stamp{}, e
	}
	return Stamp{id.VolumeSerialNumber, id.FileIndexHigh, id.FileIndexLow, id.NumberOfLinks, int64(id.FileSizeHigh)<<32 | int64(id.FileSizeLow), basic.Write, basic.Change}, nil
}
func Snapshot(path string) (Stamp, error) {
	f, e := os.Open(path)
	if e != nil {
		return Stamp{}, e
	}
	defer f.Close()
	return Handle(f)
}
func (s Stamp) Check(path string) error {
	n, e := Snapshot(path)
	if e != nil {
		return e
	}
	if s != n {
		return fmt.Errorf("%s 在读取后已变化，请重新加载", path)
	}
	return nil
}
func PathKey(p string) string { return strings.ToLower(filepath.Clean(p)) }
func CheckPath(p string, optional bool) error {
	if !filepath.IsAbs(p) {
		return fmt.Errorf("需要绝对路径：%s", p)
	}
	leaf := filepath.Base(p)
	stem, _, _ := strings.Cut(leaf, ".")
	reserved := stem != "" && !filepath.IsLocal(strings.TrimRight(stem, " "))
	if reserved || !filepath.IsLocal(leaf) || strings.ContainsAny(leaf, `<>:"/\|?*`) || strings.ContainsFunc(leaf, func(r rune) bool { return r < 32 }) || strings.TrimRight(leaf, ". ") != leaf || len(utf16.Encode([]rune(leaf))) > 255 {
		return fmt.Errorf("无效或过长的文件名：%s", leaf)
	}
	for cur := p; ; cur = filepath.Dir(cur) {
		u, e := windows.UTF16PtrFromString(cur)
		if e != nil {
			return e
		}
		a, e := windows.GetFileAttributes(u)
		if errors.Is(e, windows.ERROR_FILE_NOT_FOUND) && optional && cur == p {
			continue
		}
		if e != nil {
			return fmt.Errorf("%s: %w", cur, e)
		}
		if a&windows.FILE_ATTRIBUTE_REPARSE_POINT != 0 {
			return fmt.Errorf("路径包含链接或重解析点：%s", cur)
		}
		if cur == p && a&windows.FILE_ATTRIBUTE_DIRECTORY != 0 {
			return fmt.Errorf("不是普通文件：%s", p)
		}
		if cur == filepath.Dir(cur) {
			break
		}
	}
	return nil
}
func CheckTarget(p string) error {
	if e := CheckPath(p, true); e != nil {
		return e
	}
	s, e := Snapshot(p)
	if os.IsNotExist(e) {
		return nil
	}
	if e != nil {
		return e
	}
	return s.Writable(p)
}
func (s Stamp) Writable(p string) error {
	if s.Links != 1 || s.High|s.Low == 0 {
		return fmt.Errorf("无法确认唯一普通文件（编号或硬链接数）：%s", p)
	}
	return nil
}
func Move(src, dst string, replace bool) error {
	a, e := windows.UTF16PtrFromString(src)
	if e != nil {
		return e
	}
	b, e := windows.UTF16PtrFromString(dst)
	if e != nil {
		return e
	}
	flags := uint32(windows.MOVEFILE_WRITE_THROUGH)
	if replace {
		flags |= windows.MOVEFILE_REPLACE_EXISTING
	}
	return windows.MoveFileEx(a, b, flags)
}
func Backup(p string) string {
	ext := filepath.Ext(p)
	return strings.TrimSuffix(p, ext) + "_backup" + ext
}
func keys(p string) ([]string, error) {
	k := []string{PathKey(p)}
	s, e := Snapshot(p)
	if os.IsNotExist(e) {
		return k, nil
	}
	if e != nil {
		return nil, e
	}
	if s.High|s.Low != 0 {
		k = append(k, fmt.Sprintf("id:%x:%x:%x", s.Volume, s.High, s.Low))
	}
	return k, nil
}
func Distinct(paths []string) error {
	seen := map[string]string{}
	for _, p := range paths {
		ks, e := keys(p)
		if e != nil {
			return e
		}
		for _, k := range ks {
			if q, ok := seen[k]; ok {
				return fmt.Errorf("路径冲突：%s 与 %s；整批未启动", q, p)
			}
			seen[k] = p
		}
	}
	return nil
}

type Claims struct {
	mu   sync.Mutex
	held map[int]map[string]bool
}

func (c *Claims) Reserve(owner int, reads, writes []string) error {
	c.mu.Lock()
	defer c.mu.Unlock()
	m := map[string]bool{}
	for k, v := range c.held[owner] {
		m[k] = v
	}
	for i, set := range [][]string{reads, writes} {
		for _, p := range set {
			ks, e := keys(p)
			if e != nil {
				return e
			}
			for _, k := range ks {
				for other, h := range c.held {
					if w, ok := h[k]; other != owner && ok && (i == 1 || w) {
						return fmt.Errorf("其他页面正在使用：%s", p)
					}
				}
				m[k] = m[k] || i == 1
			}
		}
	}
	if c.held == nil {
		c.held = map[int]map[string]bool{}
	}
	c.held[owner] = m
	return nil
}
func (c *Claims) Release(owner int) { c.mu.Lock(); defer c.mu.Unlock(); delete(c.held, owner) }
