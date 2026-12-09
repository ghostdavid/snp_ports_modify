package touchstone

import (
	"bufio"
	"bytes"
	"crypto/sha256"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"slices"
	"snp_ports_modify_go/internal/files"
	"strconv"
	"strings"
	"unicode/utf8"
)

const (
	NoChange = "none"
	Convert  = "convert"
	Simplify = "simplify"
	Clean    = "clean"
)

type Preview struct {
	*Scan
	Mode, Original, Text, Note string
	CleanData, VerifiedOnLoad  bool
	Removed                    int
	simplified                 []string
	EOL                        string
}

var sourceRecord = rx(`(?i)^([ \t]*![ \t]*Generated from:)[^\r\n]*`)
var removableAux = rx(`^(?:Port[ \t]+[0-9]+[ \t]*=[ \t]*\S.*|(?i:GNDNET|NETSLIST)(?:[ \t]+.*)?)$`)
var legacy = rx(`(![ \t]*)[0-9]+`)
var numericName = rx(`^Port[0-9]+::$`)
var extraDecl = rx(`(?i)^(?:Generated from:|Port\s*\[|\d+\s+Port Network Data|\.\w*DiffChannels|")`)

func comments(h []string) string {
	var rows []string
	for _, v := range h {
		if strings.HasPrefix(strings.TrimSpace(v), "!") {
			rows = append(rows, strings.ToValidUTF8(strings.TrimRight(v, "\r\n"), "�"))
		}
	}
	return strings.Join(rows, "\n")
}
func Inspect(path string, verify, clean bool) (*Preview, error) {
	s, e := Read(path, verify)
	if e != nil {
		return nil, e
	}
	p := &Preview{Scan: s, Mode: NoChange, CleanData: clean, VerifiedOnLoad: verify, Original: comments(s.Header), Note: strings.Join(s.Notes, "\n"), EOL: "\n"}
	p.Text = p.Original
	for _, r := range s.Header {
		if strings.HasSuffix(r, "\n") {
			if strings.HasSuffix(r, "\r\n") {
				p.EOL = "\r\n"
			}
			break
		}
	}
	if len(s.Errors) > 0 {
		p.Note += "\n不可写入：" + strings.Join(s.Errors, "；")
		return p, nil
	}
	if clean && s.Data {
		f, e := os.Open(path)
		if e != nil {
			return nil, e
		}
		defer f.Close()
		p.Removed, e = p.copyTail(f, io.Discard)
		if e != nil {
			return nil, e
		}
		p.Note += fmt.Sprintf("\n数据段待删整行注释：%d 行。", p.Removed)
	}
	if s.Vendor == "cadence" {
		p.simplified = slices.Clone(s.Header)
		for j, i := range s.Rows {
			if s.Names[j] == strconv.Itoa(j+1) {
				p.simplified[i] = legacy.ReplaceAllString(p.simplified[i], "${1}"+placeholder(j+1))
			}
		}
		for i, r := range p.simplified {
			if removableAux.MatchString(body(r)) {
				p.simplified[i] = ""
			} else {
				p.simplified[i] = sourceRecord.ReplaceAllString(r, "${1}")
			}
		}
		if p.Removed > 0 || !slices.Equal(s.Header, p.simplified) {
			p.Mode = Simplify
			p.Text = comments(p.simplified)
			p.Note += "\n精简已有主表（只读）。"
		} else {
			p.Note += "\n无待精简内容。"
		}
		return p, nil
	}
	var names []string
	switch {
	case s.Vendor == "ansys":
		names, e = ansysNames(s.Names)
	case s.Numeric:
		if s.Count > 1_000_000 {
			e = errors.New("声明端口数过大，拒绝生成草稿")
		} else {
			names = make([]string, s.Count)
			for i := range names {
				names[i] = placeholder(i + 1)
			}
			p.Note += "\n仅确认矩阵位置；未提供物理端口名。"
		}
	default:
		if p.Removed > 0 {
			p.Mode = Clean
			p.Note += "\n无独立映射依据，仅清理数据段注释。"
		} else {
			p.Note += "\n无独立映射依据，不生成主表。"
		}
		return p, nil
	}
	if e == nil {
		p.Text = "!Generated from:\n! " + strings.Join(names, "\n! ")
		_, _, e = p.draft(p.Text)
	}
	if e != nil {
		p.Text = p.Original
		p.Note += "\n不可写入：" + e.Error()
		return p, nil
	}
	p.Mode = Convert
	return p, nil
}
func (p *Preview) draft(text string) ([]string, []string, error) {
	text = strings.ReplaceAll(text, "\r\n", "\n")
	if !utf8.ValidString(text) || strings.ContainsFunc(text, func(r rune) bool { return r < 32 && r != '\t' && r != '\n' || r == 0x85 || r == 0x2028 || r == 0x2029 }) {
		return nil, nil, errors.New("草稿含不支持的字符")
	}
	ls := strings.Split(text, "\n")
	if strings.TrimSpace(ls[0]) != "!Generated from:" || len(ls) < p.Count+1 {
		return nil, nil, errors.New("首行必须为 !Generated from:，其后每个端口占一行")
	}
	names := make([]string, p.Count)
	for j, line := range ls {
		line = strings.TrimSpace(line)
		if line != "" && !strings.HasPrefix(line, "!") {
			return nil, nil, fmt.Errorf("第 %d 行不是注释", j+1)
		}
		if j < 1 || j > p.Count {
			continue
		}
		n := body(line)
		if _, _, e := Fields(n, j, nil); e != nil {
			return nil, nil, e
		}
		if numericName.MatchString(n) && n != placeholder(j) || extraDecl.MatchString(n) || aux.MatchString(n) || strings.HasPrefix(n, ".") {
			return nil, nil, fmt.Errorf("第 %d 行会与编号或结构声明冲突", j+1)
		}
		names[j-1] = n
	}
	in, seen := false, false
	for i, line := range ls[p.Count+1:] {
		b := body(line)
		if i == 0 && b != "" {
			return nil, nil, errors.New("附加注释前须用单独的 ! 行分隔")
		}
		switch {
		case b == ".DiffChannels" && !seen:
			in, seen = true, true
		case b == ".EndDiffChannels" && in:
			in = false
		case in:
			if e := validateDiff(b, names); e != nil {
				return nil, nil, e
			}
		case extraDecl.MatchString(b):
			return nil, nil, fmt.Errorf("附加注释含重复或冲突声明：%s", b)
		}
	}
	if in {
		return nil, nil, errors.New("差分段缺少结束标记")
	}
	return ls, names, nil
}
func (p *Preview) CheckDraft(text string) error {
	if p.Mode != Convert {
		return nil
	}
	_, _, e := p.draft(text)
	return e
}
func (p *Preview) newHeader(text string) (string, []string, error) {
	var b strings.Builder
	b.WriteString(p.BOM)
	switch p.Mode {
	case Convert:
		ls, names, e := p.draft(text)
		if e != nil {
			return "", nil, e
		}
		anchor := len(p.Header)
		for i := range p.Source {
			anchor = min(anchor, i)
		}
		if anchor == len(p.Header) {
			anchor = 0
		}
		for i, r := range p.Header {
			if i == anchor {
				b.WriteString(strings.Join(ls, p.EOL) + p.EOL)
				for j := i; j < len(p.Header); j++ {
					if !p.Source[j] {
						if len(ls) == p.Count+1 && strings.Contains(body(p.Header[j]), "::") {
							b.WriteString("!" + p.EOL)
						}
						break
					}
				}
			}
			if !p.Source[i] {
				b.WriteString(r)
			} else if !strings.HasPrefix(strings.TrimSpace(r), "!") {
				return "", nil, errors.New("替换范围包含非注释行")
			}
		}
		return b.String(), names, nil
	case Simplify:
		for _, v := range p.simplified {
			b.WriteString(v)
		}
		names := slices.Clone(p.Names)
		for i, v := range names {
			if v == strconv.Itoa(i+1) {
				names[i] = placeholder(i + 1)
			}
		}
		return b.String(), names, nil
	case Clean:
		for _, v := range p.Header {
			b.WriteString(v)
		}
		return b.String(), nil, nil
	}
	return "", nil, errors.New("没有可写入的内容")
}

// The buffer never holds a network row. Only undecided indentation may span chunks.
func filter(r io.Reader, w io.Writer) (int, error) {
	br := bufio.NewReaderSize(r, 128*1024)
	var pending []byte
	mode, n := 0, 0
	skipLF := false
	write := func(b []byte) error {
		if len(b) == 0 {
			return nil
		}
		_, e := w.Write(b)
		return e
	}
	for {
		chunk, er := br.ReadSlice('\n')
		for len(chunk) > 0 {
			if skipLF {
				if chunk[0] == '\n' {
					chunk = chunk[1:]
				}
				skipLF = false
				if len(chunk) == 0 {
					break
				}
			}
			j := bytes.IndexAny(chunk, "\r\n")
			size := len(chunk)
			if j >= 0 {
				size = j
			}
			seg := chunk[:size]
			if mode == 0 {
				k := len(seg) - len(bytes.TrimLeft(seg, " \t"))
				pending = append(pending, seg[:k]...)
				seg = seg[k:]
				if len(seg) > 0 {
					if seg[0] == '!' {
						mode = 2
						n++
					} else {
						mode = 1
						if e := write(pending); e != nil {
							return n, e
						}
					}
					pending = pending[:0]
				}
			}
			if mode == 1 {
				if e := write(seg); e != nil {
					return n, e
				}
			}
			if j < 0 {
				break
			}
			if mode == 0 {
				if e := write(pending); e != nil {
					return n, e
				}
				pending = pending[:0]
			}
			if mode != 2 {
				if e := write(chunk[j : j+1]); e != nil {
					return n, e
				}
			} else {
				skipLF = chunk[j] == '\r'
			}
			mode = 0
			chunk = chunk[j+1:]
		}
		if er == io.EOF {
			return n, write(pending)
		}
		if er != nil && er != bufio.ErrBufferFull {
			return n, er
		}
	}
}
func (p *Preview) copyTail(f *os.File, w io.Writer) (int, error) {
	s, e := files.Handle(f)
	if e != nil {
		return 0, e
	}
	if s != p.Stamp {
		return 0, errors.New("预览后源文件已变化")
	}
	if _, e = f.Seek(p.Offset, 0); e != nil {
		return 0, e
	}
	n := 0
	if p.CleanData && p.Data {
		n, e = filter(f, w)
	} else {
		_, e = io.Copy(w, f)
	}
	if e != nil {
		return n, e
	}
	s, e = files.Handle(f)
	if e == nil && s != p.Stamp {
		e = errors.New("复制期间源文件已变化")
	}
	return n, e
}
func (p *Preview) Write(text string) (bool, error) {
	if e := files.CheckPath(p.Path, false); e != nil {
		return false, e
	}
	if e := p.Stamp.Writable(p.Path); e != nil {
		return false, e
	}
	h, names, e := p.newHeader(text)
	if e != nil {
		return false, e
	}
	f, e := os.Open(p.Path)
	if e != nil {
		return false, e
	}
	defer f.Close()
	tmp, e := os.CreateTemp(filepath.Dir(p.Path), ".snp-*"+filepath.Ext(p.Path))
	if e != nil {
		return false, e
	}
	name := tmp.Name()
	defer os.Remove(name)
	defer tmp.Close()
	out := bufio.NewWriterSize(tmp, 128*1024)
	if _, e = out.WriteString(h); e != nil {
		return false, e
	}
	hash := sha256.New()
	removed, e := p.copyTail(f, io.MultiWriter(out, hash))
	if e != nil {
		return false, e
	}
	if removed != p.Removed {
		return false, errors.New("待删除注释数变化")
	}
	if e = out.Flush(); e != nil {
		return false, e
	}
	if e = tmp.Sync(); e != nil {
		return false, e
	}
	if e = tmp.Close(); e != nil {
		return false, e
	}
	f.Close()
	check, e := Read(name, false)
	if e != nil {
		return false, e
	}
	if len(check.Errors) > 0 || check.BOM+strings.Join(check.Header, "") != h || check.Offset != int64(len(h)) || check.Data != p.Data || p.Mode != Clean && (check.Vendor != "cadence" || !slices.Equal(names, check.Names)) {
		return false, fmt.Errorf("结果抬头或数据边界回读不一致：%s", strings.Join(check.Errors, "；"))
	}
	r, e := os.Open(name)
	if e != nil {
		return false, e
	}
	defer r.Close()
	if _, e = r.Seek(check.Offset, 0); e != nil {
		return false, e
	}
	actual := sha256.New()
	if _, e = io.Copy(actual, r); e != nil {
		return false, e
	}
	r.Close()
	if !bytes.Equal(hash.Sum(nil), actual.Sum(nil)) {
		return false, errors.New("结果数据段 SHA-256 回读不符")
	}
	backup := files.Backup(p.Path)
	if e = files.CheckTarget(backup); e != nil {
		return false, e
	}
	_, e = os.Lstat(backup)
	exists := e == nil
	if e != nil && !os.IsNotExist(e) {
		return false, e
	}
	if e = files.CheckPath(p.Path, false); e != nil {
		return false, e
	}
	if e = p.Stamp.Check(p.Path); e != nil {
		return false, e
	}
	if exists {
		return false, files.Move(name, p.Path, true)
	}
	if e = files.Move(p.Path, backup, false); e != nil {
		return false, e
	}
	if e = files.Move(name, p.Path, false); e != nil {
		if restore := files.Move(backup, p.Path, false); restore != nil {
			return false, fmt.Errorf("写入失败：%w；原件在 %s，恢复失败：%s", e, backup, restore)
		}
		return false, fmt.Errorf("写入失败，已恢复原文件名：%w", e)
	}
	return true, nil
}
