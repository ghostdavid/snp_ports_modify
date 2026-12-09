package touchstone

import (
	"bufio"
	"bytes"
	"errors"
	"fmt"
	"io"
	"math"
	"math/big"
	"os"
	"path/filepath"
	"regexp"
	"slices"
	"snp_ports_modify_go/internal/files"
	"strconv"
	"strings"
)

type Scan struct {
	Path                         string
	Stamp                        files.Stamp
	Count                        int
	Header                       []string
	BOM                          string
	Offset                       int64
	Data                         bool
	Vendor, First, Matrix, Order string
	Names                        []string
	Source                       map[int]bool
	Rows                         []int
	Errors, Notes                []string
	Numeric                      bool
	standardCadencePorts         bool
	scalars                      int64
}

var rx = regexp.MustCompile
var suffix = rx(`(?i)^\.s([0-9]+)p$`)
var number = rx(`^[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[Ee][+-]?[0-9]+)?$`)
var keyword = rx(`^\[([^\]]+)\]\s*(.*)$`)

func positive(s string) int {
	if s == "" || strings.Trim(s, "0123456789") != "" {
		return -1
	}
	n, e := strconv.ParseUint(strings.TrimLeft("0"+s, "0"), 10, 31)
	if strings.Trim(s, "0") == "" {
		return 0
	}
	if e != nil {
		return -1
	}
	return int(n)
}
func Count(path string) int {
	if m := suffix.FindStringSubmatch(filepath.Ext(path)); m != nil {
		return max(0, positive(m[1]))
	}
	return 0
}
func numeric(s string) bool {
	if len(s) > 1024 || !number.MatchString(s) {
		return false
	}
	v, e := strconv.ParseFloat(s, 64)
	return e == nil && !math.IsInf(v, 0)
}
func impedance(s string) (string, bool) {
	if !numeric(s) {
		return "", false
	}
	f, _ := strconv.ParseFloat(s, 64)
	if f <= 0 {
		return "", false
	}
	v, ok := new(big.Rat).SetString(s)
	if !ok {
		return "", false
	}
	return v.RatString(), true
}
func (s *Scan) fail(f string, a ...any) { s.Errors = append(s.Errors, fmt.Sprintf(f, a...)) }
func (s *Scan) pairs() int64 {
	n := int64(s.Count)
	if s.Matrix == "full" {
		return n * n
	}
	return n * (n + 1) / 2
}
func (s *Scan) decl(line string, meta map[string]string) (string, error) {
	m := keyword.FindStringSubmatch(strings.ToLower(line))
	if m == nil {
		return "", errors.New("结构声明格式错误")
	}
	k, v := m[1], strings.TrimSpace(m[2])
	ok := false
	switch k {
	case "number of ports", "number of frequencies", "number of noise frequencies":
		n := positive(v)
		ok = n >= 0 && (k != "number of ports" || n > 0)
		if k == "number of ports" && n != s.Count {
			s.fail("[Number of Ports] %d 与后缀 %d 冲突", n, s.Count)
		}
		v = strconv.Itoa(n)
	case "matrix format":
		ok = slices.Contains([]string{"full", "lower", "upper"}, v)
		s.Matrix = v
	case "two-port data order":
		ok = s.Count == 2 && (v == "21_12" || v == "12_21")
		s.Order = v
	case "reference":
		ws := strings.Fields(v)
		ok = len(ws) == s.Count && len(ws) > 0
		for i, w := range ws {
			var good bool
			ws[i], good = impedance(w)
			ok = ok && good
		}
		v = strings.Join(ws, " ")
	case "version":
		ok = v == "2.0" || v == "2.1"
	case "network data", "noise data", "end":
		ok = v == ""
	}
	if !ok {
		return k, fmt.Errorf("不支持或无效的声明：%s", line)
	}
	if old, present := meta[k]; present && (v != old || k == "network data") {
		return k, fmt.Errorf("重复结构声明冲突：[%s]", k)
	}
	meta[k] = v
	return k, nil
}

// Peek only the frequency token: unchecked network rows need not fit in memory.
func lead(r *bufio.Reader) (byte, string, error) {
	for {
		b, e := r.ReadByte()
		if e != nil {
			return 0, "", e
		}
		if b == ' ' || b == '\t' {
			continue
		}
		if strings.ContainsRune("!#[\r\n", rune(b)) {
			return b, "", nil
		}
		token := []byte{b}
		for len(token) <= 1024 {
			b, e = r.ReadByte()
			if e == io.EOF || strings.ContainsRune(" \t\r\n!", rune(b)) {
				break
			}
			if e != nil {
				return 0, "", e
			}
			token = append(token, b)
		}
		return token[0], string(token), nil
	}
}
func Read(path string, verify bool) (*Scan, error) {
	path, e := filepath.Abs(path)
	if e != nil {
		return nil, e
	}
	f, e := os.Open(path)
	if e != nil {
		return nil, e
	}
	defer f.Close()
	id, e := files.Handle(f)
	if e != nil {
		return nil, e
	}
	s := &Scan{Path: path, Stamp: id, Count: Count(path), Source: map[int]bool{}, Matrix: "full", Order: "21_12", Vendor: "generic", First: "unchecked", scalars: -1}
	if s.Count == 0 {
		s.fail("缺少正整数 .sNp 后缀")
	}
	r := bufio.NewReaderSize(f, 65536)
	if p, _ := r.Peek(3); bytes.Equal(p, []byte{239, 187, 191}) {
		s.BOM = string(p)
		r.Discard(3)
		s.Offset = 3
	}
	meta := map[string]string{}
	option, repr := "", ""
	optionConflict := false
	for { // Preserve indentation and the exact byte offset of the first data line.
		var indent strings.Builder
		for {
			b, er := r.Peek(1)
			if er != nil || b[0] != ' ' && b[0] != '\t' {
				break
			}
			v, _ := r.ReadByte()
			indent.WriteByte(v)
		}
		b, er := r.Peek(1)
		if er != nil && er != io.EOF {
			return nil, er
		}
		if len(b) == 0 {
			if indent.Len() > 0 {
				s.Header = append(s.Header, indent.String())
				s.Offset += int64(indent.Len())
			}
			s.First = "absent"
			break
		}
		if !strings.ContainsRune("!#[\r\n", rune(b[0])) {
			_, tok, er := lead(r)
			if er != nil {
				return nil, er
			}
			_, net := meta["network data"]
			if !numeric(tok) || len(meta) > 0 && !net {
				s.First = "invalid"
				s.fail("无法确认首个实际网络频点起点")
			} else {
				s.Data = true
				if verify {
					if _, e = f.Seek(s.Offset, 0); e != nil {
						return nil, e
					}
					r.Reset(f)
					if e = s.first(r); e != nil {
						return nil, e
					}
				}
			}
			break
		}
		raw, er := r.ReadString('\n')
		if er != nil && er != io.EOF {
			return nil, er
		}
		raw = indent.String() + raw
		data := strings.TrimSpace(strings.SplitN(raw, "!", 2)[0])
		if strings.HasPrefix(data, "#") {
			w := strings.Fields(strings.ToLower(data[1:]))
			if len(w) == 5 && slices.Contains([]string{"hz", "khz", "mhz", "ghz", "thz"}, w[0]) && w[1] == "s" && slices.Contains([]string{"ma", "ri", "db"}, w[2]) && w[3] == "r" {
				if z, ok := impedance(w[4]); ok {
					v := w[0] + ":" + w[2] + ":" + z
					if option != "" && option != v {
						optionConflict = true
					}
					option = v
					repr = w[2]
				} else {
					s.fail("参考阻抗无效")
				}
			} else {
				s.fail("无法确认 S 参数选项行：%s", data)
			}
		} else if strings.HasPrefix(data, "[") {
			k, e := s.decl(data, meta)
			if e != nil {
				s.fail("第 %d 行：%s", len(s.Header)+1, e)
			} else if k == "end" || k == "noise data" {
				s.First = "absent"
				break
			}
		} else if data != "" {
			s.fail("抬头数据边界不明")
		}
		s.Header = append(s.Header, raw)
		s.Offset += int64(len(raw))
	}
	if option == "" {
		s.fail("缺少有效的 S 参数选项行")
	} else if optionConflict {
		s.fail("选项行冲突")
		repr = ""
	}
	s.vendor(repr)
	if current, e := files.Handle(f); e != nil || current != id {
		s.fail("扫描期间文件变化或无法复核")
	}
	s.Numeric = len(s.Errors) == 0 && (s.Vendor == "ads" || s.Vendor == "generic" && (meta["number of ports"] == strconv.Itoa(s.Count) || s.First == "verified"))
	actual := "未核验"
	if s.scalars >= 0 {
		actual = fmt.Sprintf("%d 个复数", s.scalars/2)
		if s.scalars%2 != 0 {
			actual += "，另有未配对标量"
		}
	}
	evidence := "无厂商端口表"
	switch s.Vendor {
	case "ansys":
		evidence = fmt.Sprintf("Ansys 编号映射 %d 条", len(s.Names))
	case "cadence":
		evidence = fmt.Sprintf("Cadence 主表 %d 条", len(s.Names))
	case "ads":
		evidence = "ADS 网络声明及列头"
	}
	s.Notes = append([]string{fmt.Sprintf("后缀 %d；%s；%s 首点预期 %d 个复数，实有：%s", s.Count, evidence, s.Matrix, s.pairs(), actual)}, s.Notes...)
	if n := meta["number of ports"]; n != "" {
		s.Notes = append(s.Notes, "[Number of Ports] "+n)
	}
	if s.First == "absent" {
		s.Notes = append(s.Notes, "无网络频点，仅核对抬头。")
	}
	return s, nil
}
func (s *Scan) first(r *bufio.Reader) error {
	total := int64(-1)
	eof := false
	for {
		line, e := r.ReadString('\n')
		if e != nil && e != io.EOF {
			return e
		}
		w := strings.Fields(strings.SplitN(line, "!", 2)[0])
		if len(w) > 0 {
			body := strings.ToLower(strings.TrimSpace(strings.SplitN(line, "!", 2)[0]))
			if body == "[end]" || body == "[noise data]" {
				break
			}
			if total >= 0 && total%2 != 0 {
				s.fail("首频点标量未配对，边界不明")
				break
			}
			if total >= 0 && len(w)%2 != 0 && numeric(w[0]) {
				break
			}
			for _, v := range w {
				if !numeric(v) {
					s.fail("首频点包含非数值或未知结构")
					s.First = "invalid"
					return nil
				}
			}
			if total < 0 {
				total = int64(len(w) - 1)
			} else {
				total += int64(len(w))
			}
			s.scalars = total
			if total > 2*s.pairs() {
				s.fail("首频点标量超过声明布局")
				break
			}
		}
		if e == io.EOF {
			eof = true
			break
		}
	}
	switch {
	case len(s.Errors) > 0 || total < 0:
		s.First = "invalid"
	case total == 2*s.pairs():
		s.First = "verified"
	case eof:
		s.First = "truncated"
		s.Notes = append(s.Notes, "文件末尾首点截断，不补造数值。")
	default:
		s.First = "invalid"
		s.fail("首频点提前结束，与矩阵布局冲突")
	}
	return nil
}
func Validated(path string) (*Scan, error) {
	s, e := Read(path, true)
	if e != nil {
		return nil, e
	}
	if s.Vendor != "cadence" || len(s.Rows) != s.Count {
		s.fail("缺少与后缀一致的 Cadence 主表")
	}
	if s.First != "verified" && s.First != "absent" {
		s.fail("首频点不完整或无法核验")
	}
	if !s.standardCadencePorts {
		s.Errors = slices.Insert(s.Errors, 0, "端口注释不是 Cadence 标准格式，请先在「端口注释转换」中转换，再重新加载")
	}
	if len(s.Errors) > 0 {
		return nil, errors.New(strings.Join(s.Errors, "；"))
	}
	return s, nil
}
