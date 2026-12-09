package desktop

import (
	"context"
	"fmt"
	"github.com/egoist/mygo"
	"github.com/egoist/mygo/ui"
	"os"
	"path/filepath"
	"runtime"
	"slices"
	"snp_ports_modify_go/internal/cadence"
	"snp_ports_modify_go/internal/files"
	"snp_ports_modify_go/internal/jobs"
	ts "snp_ports_modify_go/internal/touchstone"
	"strings"
	"sync"
	"unicode/utf8"
)

const Title = "S参数端口批处理 for Cadence Sigrity"

var labels = []string{"端口注释转换", "端口裁剪", "端口自由切", "端口顺序调整"}

type document struct {
	path, label string
	scan        *ts.Scan
	preview     *ts.Preview
	draft       string
	order       []int
	width       float32
}
type page struct {
	id                                        int
	docs                                      []*document
	choices, inputs                           []string
	choice                                    string
	selected                                  int
	exe, hit, miss                            string
	visible, auto, clean, verify, matchCase   bool
	keywords, baseline, csv, priority, fields string
	left, height                              float32
	rows, right, logList                      ui.ListState
	chosen                                    ui.Selection[int]
	logs                                      []string
	logWidth                                  float32
	busy                                      bool
	stop                                      context.CancelFunc
}
type App struct {
	win     *mygo.Window
	tab     int
	pages   [4]*page
	claims  files.Claims
	author  string
	pool    chan struct{}
	closing bool
}

func New(author string) *App {
	a := &App{author: author, pool: make(chan struct{}, min(32, runtime.GOMAXPROCS(0)+4))}
	for i := range a.pages {
		p := &page{id: i, exe: cadence.DefaultExe(), hit: "Port", miss: "Open", auto: true, clean: true, priority: "器件名", fields: "BGA,DIE", left: 50, height: 70}
		p.logList.FollowEnd = true
		p.log("就绪")
		a.pages[i] = p
	}
	return a
}
func (p *page) log(s string) {
	for _, line := range strings.Split(strings.ReplaceAll(s, "\r\n", "\n"), "\n") {
		p.logs = append(p.logs, line)
		p.logWidth = max(p.logWidth, lineWidth(line))
	}
}
func lineWidth(s string) float32 {
	var w float32 = 24
	for _, r := range s {
		if r < 128 {
			w += 9
		} else {
			w += 16
		}
	}
	return w
}
func (p *page) current() *document {
	if p.selected < 0 || p.selected >= len(p.docs) {
		return nil
	}
	return p.docs[p.selected]
}
func (p *page) paths() []string {
	paths := make([]string, len(p.docs))
	for i, d := range p.docs {
		paths[i] = d.path
	}
	return paths
}
func (p *page) directory() string {
	if d := p.current(); d != nil {
		return filepath.Dir(d.path)
	}
	v, _ := os.Getwd()
	return v
}
func (p *page) resetLists() { p.rows = ui.ListState{}; p.right = ui.ListState{}; p.chosen.Clear() }
func (p *page) setDocs(ds []*document) {
	p.docs = ds
	p.inputs = p.paths()
	p.choices = nil
	p.choice = ""
	p.selected = 0
	p.resetLists()
	for i, d := range ds {
		d.label = fmt.Sprintf("%d. %s", i+1, filepath.Base(d.path))
		p.choices = append(p.choices, d.label)
	}
	if len(ds) > 0 {
		p.choice = ds[0].label
	}
}
func (a *App) confirm(title, detail, action string) bool {
	r, e := mygo.Dialog.Message(mygo.MessageOptions{Parent: a.win, Type: mygo.MessageQuestion, Title: title, Message: title, Detail: detail, Buttons: []string{action, "取消"}, DefaultButton: 1, CancelButton: 1})
	return e == nil && r.Button == 0
}
func (a *App) notify(title, msg string) {
	mygo.Dialog.Message(mygo.MessageOptions{Parent: a.win, Type: mygo.MessageInfo, Title: title, Message: title, Detail: msg, Buttons: []string{"确定"}})
}
func (a *App) pick(p *page, title, extension, name, dir string, multi bool) []string {
	paths, e := mygo.Dialog.Open(mygo.OpenDialogOptions{Parent: a.win, Title: title, DefaultPath: dir, Multiple: multi, Filters: []mygo.FileFilter{{Name: name, Extensions: []string{extension}}}})
	if e != nil {
		p.log(e.Error())
	}
	return paths
}
func (a *App) chooseExe(p *page) {
	dir := p.directory()
	if filepath.IsAbs(p.exe) {
		dir = filepath.Dir(p.exe)
	}
	if paths := a.pick(p, "选择 Cadence 执行程序", "exe", "应用程序", dir, false); len(paths) == 1 {
		p.exe = paths[0]
	}
}
func (a *App) chooseFiles(p *page) {
	if p.busy {
		return
	}
	paths := a.pick(p, "加载 S 参数文件", "s*p", "S 参数文件", p.directory(), p.id != 2)
	if len(paths) > 0 {
		a.load(p, paths, false)
	}
}
func (a *App) hold(p *page, reads, writes []string) bool {
	if p.busy {
		return false
	}
	if e := a.claims.Reserve(p.id, reads, writes); e != nil {
		p.log(e.Error())
		return false
	}
	p.busy = true
	return true
}
func (a *App) release(p *page) { p.busy = false; p.stop = nil; a.claims.Release(p.id) }
func readDoc(path string, id int, verify, clean bool, priority, fields string) (*document, error) {
	d := &document{}
	if id == 0 {
		v, e := ts.Inspect(path, verify, clean)
		if e != nil {
			return nil, e
		}
		d.preview = v
		d.scan = v.Scan
		d.draft = v.Text
	} else {
		s, e := ts.Validated(path)
		if e != nil {
			return nil, e
		}
		if e = jobs.NamesOK(s.Names, id != 3); e != nil {
			return nil, e
		}
		d.scan = s
		if id == 3 {
			d.order, e = ts.SortOrder(s.Names, priority == "网络名", ts.Components(fields))
			if e != nil {
				return nil, e
			}
		}
	}
	d.path = d.scan.Path
	for _, n := range d.scan.Names {
		d.width = max(d.width, lineWidth(n)+64)
	}
	return d, nil
}
func (a *App) load(p *page, paths []string, keep bool) {
	if len(paths) == 0 {
		return
	}
	if e := files.Distinct(paths); e != nil {
		p.log(e.Error())
		return
	}
	if !a.hold(p, paths, nil) {
		if keep {
			restoreOptions(p)
		}
		return
	}
	verify, clean := len(paths) == 1 && p.verify, p.clean
	priority, fields, id := p.priority, p.fields, p.id
	p.log(fmt.Sprintf("正在读取 %d 个文件", len(paths)))
	go func() {
		ds := make([]*document, len(paths))
		errs := make([]error, len(paths))
		var wg sync.WaitGroup
		for i, path := range paths {
			a.pool <- struct{}{}
			wg.Go(func() {
				defer func() { <-a.pool }()
				ds[i], errs[i] = readDoc(path, id, verify, clean, priority, fields)
			})
		}
		wg.Wait()
		a.win.Update(func() {
			defer a.release(p)
			failed := false
			for i, e := range errs {
				if e != nil {
					failed = true
					p.log(filepath.Base(paths[i]) + "：" + e.Error())
				}
			}
			if failed && (id == 0 || id == 2) {
				restoreOptions(p)
				return
			}
			var accepted []*document
			for i, d := range ds {
				if d == nil {
					continue
				}
				if keep && i < len(p.docs) && p.docs[i].scan.Stamp == d.scan.Stamp && p.docs[i].preview.Mode == ts.Convert && d.preview.Mode == ts.Convert {
					d.draft = p.docs[i].draft
				}
				accepted = append(accepted, d)
				if d.preview != nil {
					p.log(filepath.Base(d.path) + "：" + d.preview.Note)
				} else {
					p.log(filepath.Base(d.path) + "：" + strings.Join(d.scan.Notes, "；"))
				}
			}
			idx := p.selected
			p.setDocs(accepted)
			p.inputs = slices.Clone(paths) // Even skipped inputs occupy their paths during output preflight.
			if keep && idx < len(accepted) {
				p.selected = idx
				p.choice = accepted[idx].label
			}
			p.verify = verify
			p.log(fmt.Sprintf("已加载 %d 个文件", len(accepted)))
		})
	}()
}
func restoreOptions(p *page) {
	if d := p.current(); d != nil && d.preview != nil {
		p.clean = d.preview.CleanData
		p.verify = d.preview.VerifiedOnLoad
	}
}
func (a *App) sort(p *page) {
	if p.busy {
		return
	}
	for _, d := range p.docs {
		v, e := ts.SortOrder(d.scan.Names, p.priority == "网络名", ts.Components(p.fields))
		if e != nil {
			p.log(e.Error())
			return
		}
		d.order = v
	}
	p.resetLists()
	if len(p.docs) > 0 {
		p.log("已按" + p.priority + "重新排列所有文件")
	}
}
func (a *App) openCSV(p *page) {
	paths := a.pick(p, "加载关键词 CSV", "csv", "CSV 文件", p.directory(), false)
	if len(paths) == 0 || !a.hold(p, paths, nil) {
		return
	}
	path := paths[0]
	go func() {
		text, e := jobs.ReadCSV(path)
		a.win.Update(func() {
			defer a.release(p)
			if e != nil {
				p.log(e.Error())
				return
			}
			if p.keywords != p.baseline && !a.confirm("替换未保存的关键词？", filepath.Base(path), "替换") {
				return
			}
			p.keywords = text
			p.baseline = text
			p.csv = path
			p.log("已加载 CSV：" + path)
		})
	}()
}
func (a *App) saveCSV(p *page) {
	var dirs []string
	path := p.csv
	if path != "" {
		dirs = []string{filepath.Dir(path)}
	} else {
		for _, d := range p.docs {
			dirs = append(dirs, filepath.Dir(d.path))
		}
		if len(dirs) == 0 {
			p.log("请先加载 S 参数文件以确定新 CSV 目录")
			return
		}
		var e error
		path, e = mygo.Dialog.Save(mygo.SaveDialogOptions{Parent: a.win, Title: "保存检索关键词", DefaultPath: filepath.Join(dirs[0], "keywords.csv"), Filters: []mygo.FileFilter{{Name: "CSV 文件", Extensions: []string{"csv"}}}})
		if e != nil {
			p.log(e.Error())
			return
		}
		if path == "" {
			return
		}
		if filepath.Ext(path) == "" {
			path += ".csv"
		}
	}
	if !a.hold(p, nil, []string{path}) {
		return
	}
	text := p.keywords
	go func() {
		e := jobs.SaveCSV(path, text, dirs)
		a.win.Update(func() {
			defer a.release(p)
			if e != nil {
				p.log(e.Error())
				return
			}
			p.csv, p.baseline = path, text
			p.log("已保存：" + path)
		})
	}()
}
func moveRows(order, rows []int, to int) []int {
	if to < 0 || to > len(order) {
		return order
	}
	take := make([]bool, len(order))
	for _, i := range rows {
		if i < 0 || i >= len(order) {
			return order
		}
		take[i] = true
	}
	out := make([]int, 0, len(order))
	insert := func() {
		for i, v := range order {
			if take[i] {
				out = append(out, v)
			}
		}
	}
	for i, v := range order {
		if i == to {
			insert()
		}
		if !take[i] {
			out = append(out, v)
		}
	}
	if to == len(order) {
		insert()
	}
	return out
}
func (p *page) hasWork() bool {
	if p.id == 0 {
		return slices.ContainsFunc(p.docs, func(d *document) bool { return d.preview.Mode != ts.NoChange })
	}
	return len(p.docs) > 0
}
func clipLog(text string) string { return strings.ToValidUTF8(text, string(utf8.RuneError)) }
