package touchstone

import (
	"fmt"
	"slices"
	"strconv"
	"strings"
	"unicode/utf8"
)

var cadMarker = rx(`(?i)^generated from:`)
var cadHint = rx(`(?i)^(?:\.(?:End)?DiffChannels\b|Layout Workbench Version:|TouchstoneFormatFlag\s*=)`)
var aux = rx(`(?i)^(?:Port\s+[0-9]+\s*=|GNDNET\b|NETSLIST\b)`)
var anRow = rx(`(?i)^Port\s*\[`)
var anMap = rx(`(?i)^Port\[([0-9]+)\]\s*=\s*(.+)$`)
var export = rx(`(?i)^Touchstone file exported from\s+(?:HFSS|Ansys|Circuit)\b`)
var terminal = rx(`(?i)^Terminal data exported$`)
var tags = rx(`(?i)^(File|Generated|Design|Project|Setup|Solution)\s*:`)
var adsDecl = rx(`(?i)^\S+\s+Port\s+Network\s+Data\s+from\b`)
var adsMap = rx(`(?i)^([0-9]+)\s+Port Network Data from\s+.+?\s+block$`)
var freq = rx(`(?i)^freq(?:\s|$)`)
var mag = rx(`(?i)^(?:mag|ang)s`)
var adsHint = rx(`(?i)^(?:freq\s+)?(?:mag|ang)s[0-9]`)
var dateTag = rx(`(?i)^Created\s+(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)\s+\w+\s+\d+\s+\d+:\d+:\d+\s+\d{4}$`)
var diffMarker = rx(`(?i)^\.(?:End)?DiffChannels\b`)
var diff = rx(`^"[^"]+"(?:\s+"[^"]+"){10}$`)
var quoted = rx(`"([^"]+)"`)

func body(raw string) string {
	line := strings.TrimSpace(raw)
	if !strings.HasPrefix(line, "!") {
		return ""
	}
	return strings.TrimSpace(line[1:])
}
func (s *Scan) vendor(repr string) {
	var cad, an, ads, orphan bool
	var markers, decl, columns []int
	cs := make([]string, len(s.Header))
	for i, row := range s.Header {
		b := body(row)
		cs[i] = b
		if !utf8.ValidString(row) {
			s.fail("第 %d 行不是 UTF-8", i+1)
		}
		if strings.Contains(strings.TrimSuffix(strings.TrimSuffix(row, "\n"), "\r"), "\r") {
			s.fail("抬头含无法安全区分的回车分行")
		}
		if cadMarker.MatchString(b) {
			markers = append(markers, i)
			cad = true
		}
		cad = cad || cadHint.MatchString(b)
		an = an || anRow.MatchString(b) || export.MatchString(b) || terminal.MatchString(b)
		ads = ads || adsHint.MatchString(b)
		if adsDecl.MatchString(b) {
			ads = true
			decl = append(decl, i)
		}
		if freq.MatchString(b) {
			columns = append(columns, i)
		}
		orphan = orphan || strings.HasPrefix(strings.ToLower(b), "port") && aux.MatchString(b)
	}
	var vs []string
	for _, v := range []struct {
		name string
		ok   bool
	}{{"cadence", cad}, {"ansys", an}, {"ads", ads}} {
		if v.ok {
			vs = append(vs, v.name)
		}
	}
	if len(vs) > 1 {
		s.fail("厂商声明混杂：%s", strings.Join(vs, ", "))
		return
	}
	if len(vs) == 0 {
		if orphan {
			s.fail("存在辅助记录但无主表")
		}
		return
	}
	s.Vendor = vs[0]
	switch s.Vendor {
	case "cadence":
		s.cadence(cs, markers)
	case "ansys":
		s.ansys(cs)
	case "ads":
		s.ads(cs, decl, columns, repr)
	}
}
func validateDiff(line string, names []string) error {
	if !diff.MatchString(line) {
		return fmt.Errorf("差分声明必须有 11 个非空双引号字段")
	}
	f := quoted.FindAllStringSubmatch(line, -1)
	for j := 0; j < 4; j++ {
		idx := positive(f[7+j][1])
		if idx < 0 || idx >= len(names) || names[idx] != f[3+j][1] {
			return fmt.Errorf("差分完整名与零基索引不能绑定")
		}
		_, net, _ := strings.Cut(names[idx], "::")
		if net != f[1+j%2][1] {
			return fmt.Errorf("差分网名与主表不能绑定")
		}
	}
	return nil
}
func (s *Scan) cadence(cs []string, markers []int) {
	if len(markers) != 1 {
		s.fail("Cadence 来源标记缺失或重复")
		return
	}
	priorErrors := len(s.Errors)
	standardNames := true
	s.Source[markers[0]] = true
	for i := markers[0] + 1; i < len(cs); i++ {
		b := cs[i]
		if b == "" || strings.HasPrefix(b, ".") || strings.HasPrefix(b, `"`) || aux.MatchString(b) || cadHint.MatchString(b) || strings.HasPrefix(strings.ToLower(b), "computer host name:") || !strings.Contains(b, "::") && strings.Trim(b, "0123456789") != "" {
			break
		}
		k := len(s.Names) + 1
		if b == strconv.Itoa(k) || !utf8.ValidString(b) {
			standardNames = false
		} else if _, _, e := Fields(b, k, nil); e != nil {
			s.fail("第 %d 行：%s", i+1, e)
		}
		s.Names = append(s.Names, b)
		s.Rows = append(s.Rows, i)
		s.Source[i] = true
	}
	if len(s.Names) != s.Count || s.Count == 0 {
		s.fail("Cadence 主表 %d 行，后缀 %d", len(s.Names), s.Count)
	}
	in := false
	for i, b := range cs {
		switch {
		case b == ".DiffChannels" || b == ".EndDiffChannels":
			start := b == ".DiffChannels"
			if start == in {
				s.fail("第 %d 行差分段起止不匹配", i+1)
			}
			in = start
		case in:
			if e := validateDiff(b, s.Names); e != nil {
				s.fail("第 %d 行：%s", i+1, e)
			}
		case diffMarker.MatchString(b):
			s.fail("第 %d 行差分标记无效", i+1)
		}
	}
	if in {
		s.fail("差分段缺少结束标记")
	}
	s.standardCadencePorts = standardNames && len(s.Errors) == priorErrors
}
func (s *Scan) ansys(cs []string) {
	names := map[int]string{}
	a, t := 0, 0
	for i, b := range cs {
		switch {
		case export.MatchString(b):
			a++
			s.Source[i] = true
			var got []string
			for j := i + 1; j < len(cs); j++ {
				m := tags.FindStringSubmatch(cs[j])
				if m == nil {
					break
				}
				s.Source[j] = true
				got = append(got, strings.ToLower(m[1]))
			}
			if strings.Join(got, " ") != "file generated design project setup solution" {
				s.Notes = append(s.Notes, "Ansys 导出元数据不全或次序不同。")
			}
		case terminal.MatchString(b):
			t++
			s.Source[i] = true
		case anRow.MatchString(b):
			s.Source[i] = true
			m := anMap.FindStringSubmatch(b)
			if m == nil {
				s.fail("第 %d 行端口映射无效", i+1)
				continue
			}
			k := positive(m[1])
			if k <= 0 || k > s.Count || names[k] != "" || strings.Contains(m[2], "::") {
				s.fail("第 %d 行映射重复、越界或名称含 ::", i+1)
				continue
			}
			names[k] = m[2]
		}
	}
	if a > 1 || t > 1 {
		s.fail("重复的 Ansys 来源标记")
	}
	if len(names) != s.Count {
		s.fail("Ansys 映射 %d 条，后缀 %d", len(names), s.Count)
		return
	}
	for k := 1; k <= len(names); k++ {
		s.Names = append(s.Names, names[k])
	}
}
func (s *Scan) ads(cs []string, decl, cols []int, repr string) {
	if len(decl) != 1 || len(cols) != 1 || decl[0] >= cols[0] {
		s.fail("ADS 网络声明或 freq 列头缺失、重复或顺序错误")
		return
	}
	d, c := decl[0], cols[0]
	m := adsMap.FindStringSubmatch(cs[d])
	if m == nil || positive(m[1]) != s.Count || s.Count == 0 || repr != "ma" {
		s.fail("ADS 声明与后缀不符或非 MA 列对")
		return
	}
	s.Source[d] = true
	s.Source[c] = true
	labels := strings.Fields(strings.ToLower(cs[c]))[1:]
	for j := c + 1; j < len(cs) && mag.MatchString(cs[j]); j++ {
		s.Source[j] = true
		labels = append(labels, strings.Fields(strings.ToLower(cs[j]))...)
	}
	for i, b := range cs {
		if dateTag.MatchString(b) {
			s.Source[i] = true
		}
		if adsHint.MatchString(b) && !s.Source[i] {
			s.fail("第 %d 行列标签不在列头区域内", i+1)
		}
	}
	if int64(len(labels)) != 2*s.pairs() {
		s.fail("ADS 列对数量与矩阵不符")
		return
	}
	var pairs [][2]int
	seen := map[[2]int]bool{}
	for j := 0; j < len(labels); j += 2 {
		digits, ok := strings.CutPrefix(labels[j], "mags")
		if !ok || len(digits) < 2 || len(digits) > 2*len(strconv.Itoa(s.Count)) || labels[j+1] != "angs"+digits || digits[0] == '0' {
			s.fail("ADS 列对不匹配")
			return
		}
		var p [2]int
		num := 0
		for k := 1; k < len(digits); k++ {
			x, y := positive(digits[:k]), positive(digits[k:])
			if digits[k] != '0' && x > 0 && x <= s.Count && y > 0 && y <= s.Count {
				num++
				p = [2]int{x, y}
			}
		}
		if num != 1 || seen[p] || s.Matrix == "upper" && p[0] > p[1] || s.Matrix == "lower" && p[0] < p[1] {
			s.fail("ADS 下标歧义、重复或超出布局：%s", digits)
			return
		}
		seen[p] = true
		pairs = append(pairs, p)
	}
	if s.Count != 1 && (s.Count != 2 && s.Count != 4 || s.Matrix != "full") {
		s.Notes = append(s.Notes, "ADS 列对齐全，列序未经独立确认。")
		return
	}
	if !slices.IsSortedFunc(pairs, func(a, b [2]int) int {
		i, j := 0, 1
		if s.Count == 2 && s.Order == "21_12" {
			i, j = 1, 0
		}
		if a[i] != b[i] {
			return a[i] - b[i]
		}
		return a[j] - b[j]
	}) {
		s.fail("ADS 列序不符合已知布局")
	}
}
