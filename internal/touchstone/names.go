package touchstone

import (
	"cmp"
	"fmt"
	"slices"
	"strconv"
	"strings"
)

var prefix = rx(`^(?:Port[0-9]+_)+`)
var wave = rx(`(?i)^(WavePort_[0-9]+)_(.+)$`)
var coord = rx(`^[A-Za-z]{1,3}[0-9]+$`)
var dotted = rx(`^([^.:]+)\.([^.:]+)\.([^.:]+)$`)
var colon = rx(`^([^:]+):([^:]+)$`)
var termName = rx(`^(.+)_(T[0-9]+)$`)
var chunks = rx(`[0-9]+|[^0-9]+`)

func Components(text string) []string {
	var fs []string
	for _, v := range strings.FieldsFunc(text, func(r rune) bool { return r == ',' || r == '，' }) {
		if t := strings.TrimSpace(v); t != "" {
			fs = append(fs, t)
		}
	}
	slices.SortStableFunc(fs, func(a, b string) int { return len(b) - len(a) })
	return fs
}
func Fields(name string, idx int, fields []string) (string, string, error) {
	left, net, ok := strings.Cut(name, "::")
	p := prefix.FindString(left)
	b := left[len(p):]
	if !ok || strings.Contains(net, "::") || strings.Contains(name, ":::") || strings.TrimSpace(b) == "" {
		return "", "", fmt.Errorf("第 %d 条不是无歧义的完整名：%s", idx, name)
	}
	if name == fmt.Sprintf("Port%d::", idx) {
		return "", "", nil
	}
	for _, f := range fields {
		low, needle := strings.ToLower(b), strings.ToLower(f)
		if low == needle || strings.HasPrefix(low, needle+"_") {
			return f, net, nil
		}
	}
	if m := wave.FindStringSubmatch(b); m != nil {
		return m[1], net, nil
	}
	if p != "" {
		i := strings.LastIndexByte(b, '_')
		if i > 0 && coord.MatchString(b[i+1:]) {
			b = b[:i]
		}
		return b, net, nil
	}
	return "", net, nil
}
func ansysNames(names []string) ([]string, error) {
	type parts struct{ a, b, net string }
	ps := make([]parts, len(names))
	mapping := map[string]map[parts]bool{}
	for i, n := range names {
		p := parts{a: n}
		d, c, t := dotted.FindStringSubmatch(n), colon.FindStringSubmatch(n), termName.FindStringSubmatch(n)
		count := 0
		for _, m := range [][]string{d, c, t} {
			if m != nil {
				count++
			}
		}
		if count == 1 {
			switch {
			case d != nil:
				p = parts{d[1], d[2], d[3]}
			case c != nil:
				p = parts{c[1], "", c[2]}
			case t != nil:
				p = parts{t[2], "", t[1]}
			}
		}
		ps[i] = p
		if p.b != "" {
			left := p.a + "_" + p.b
			if mapping[left] == nil {
				mapping[left] = map[parts]bool{}
			}
			mapping[left][parts{a: p.a, b: p.b}] = true
		}
	}
	out := make([]string, len(ps))
	for i, p := range ps {
		left := p.a
		if p.b != "" {
			left += "_" + p.b
		}
		n := left + "::" + p.net
		_, _, e := Fields(n, i+1, nil)
		if e != nil || strings.Contains(names[i], "::") || prefix.MatchString(left) || strings.TrimSpace(n) != n || n == fmt.Sprintf("Port%d::", i+1) || len(mapping[left]) > 1 || p.b == "" && (len(mapping[left]) != 0 || wave.MatchString(left)) {
			return nil, fmt.Errorf("第 %d 个源名称无法无歧义转入主表：%s", i+1, names[i])
		}
		out[i] = n
	}
	return out, nil
}
func natural(a, b []string) int {
	if len(a) == 0 || len(b) == 0 {
		return cmp.Compare(len(b), len(a))
	}
	for i := 0; i < min(len(a), len(b)); i++ {
		x, y := a[i], b[i]
		dx, dy := x[0] >= '0' && x[0] <= '9', y[0] >= '0' && y[0] <= '9'
		if dx != dy {
			if dx {
				return 1
			}
			return -1
		}
		if dx {
			x = strings.TrimLeft(x, "0")
			y = strings.TrimLeft(y, "0")
			if len(x) != len(y) {
				return cmp.Compare(len(x), len(y))
			}
		}
		if z := strings.Compare(x, y); z != 0 {
			return z
		}
	}
	return cmp.Compare(len(a), len(b))
}
func SortOrder(names []string, netFirst bool, fields []string) ([]int, error) {
	order := make([]int, len(names))
	keys := make([][2][]string, len(names))
	for i, n := range names {
		a, b, e := Fields(n, i+1, fields)
		if e != nil {
			return nil, e
		}
		if netFirst {
			a, b = b, a
		}
		keys[i] = [2][]string{chunks.FindAllString(strings.ToLower(a), -1), chunks.FindAllString(strings.ToLower(b), -1)}
		order[i] = i
	}
	slices.SortStableFunc(order, func(a, b int) int {
		if v := natural(keys[a][0], keys[b][0]); v != 0 {
			return v
		}
		return natural(keys[a][1], keys[b][1])
	})
	return order, nil
}
func placeholder(i int) string { return "Port" + strconv.Itoa(i) + "::" }
