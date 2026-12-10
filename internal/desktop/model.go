package desktop

import (
	"cmp"
	"context"
	"fmt"
	"github.com/egoist/mygo"
	"github.com/egoist/mygo/ui"
	"os"
	"path/filepath"
	"slices"
	"snp_ports_modify_go/internal/files"
	"snp_ports_modify_go/internal/jobs"
	ts "snp_ports_modify_go/internal/touchstone"
	"strings"
	"unicode/utf8"
)

const Title = "S参数端口后处理 for Cadence Sigrity"
const loadSParams = "加载 S 参数"

var workTabs = [...]string{"端口注释转换", "端口批量裁切", "端口自由切", "端口顺序调整"}

type document struct {
	path, label string
	scan        *ts.Scan
	preview     *ts.Preview
	draft       string
	order       []int
	portLabels  []string
	width       float32
}
type page struct {
	id                                        int
	docs                                      []*document
	choices, inputs                           []string
	choice                                    string
	selected                                  int
	hit, miss                                 string
	clean, verify, matchCase                  bool
	keywords, baseline, csv, priority, fields string
	left, height                              float32
	rows, right, logList                      ui.ListState
	chosen                                    ui.Selection[int]
	anchor, cursor                            int
	logs                                      []string
	logWidth                                  float32
	busy                                      bool
	stop                                      context.CancelFunc
}
type App struct {
	win                  *mygo.Window
	tab                  int
	pages                [len(workTabs)]*page
	claims               files.Claims
	aboutLabel, licenses string
	settings             settings
	pool                 *workers
	closing              bool
}

func New(author, licenses string) *App {
	s := defaultSettings()
	a := &App{aboutLabel: cmp.Or(author, aboutTitle), licenses: licenses, settings: s, pool: newWorkers(s.threads)}
	for i := range a.pages {
		p := &page{id: i, hit: "Port", miss: "Open", clean: true, priority: "器件名", fields: "BGA,DIE", left: 50, height: 70}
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
func (p *page) resetLists() {
	p.rows, p.right = ui.ListState{}, ui.ListState{}
	p.chosen.Clear()
	p.anchor, p.cursor = -1, -1
}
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
func (a *App) chooseFiles(p *page) {
	if p.busy {
		return
	}
	paths := a.pick(p, loadSParams, "s*p", "S 参数文件", p.directory(), p.id != 2)
	if len(paths) > 0 {
		a.load(p, paths, false)
	}
}
func (p *page) begin() bool {
	if p.busy {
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
	if id == 2 {
		d.portLabels = make([]string, len(d.scan.Names))
		for i, n := range d.scan.Names {
			d.portLabels[i] = fmt.Sprintf("%d.  %s", i+1, n)
		}
	} else if id == 3 {
		for _, n := range d.scan.Names {
			d.width = max(d.width, lineWidth(n)+64)
		}
	}
	return d, nil
}
func (a *App) load(p *page, paths []string, keep bool) {
	if len(paths) == 0 || !p.begin() {
		return
	}
	verify, clean := len(paths) == 1 && p.verify, p.clean
	priority, fields, id := p.priority, p.fields, p.id
	p.log(fmt.Sprintf("正在读取 %d 个文件", len(paths)))
	go func() {
		ds := make([]*document, len(paths))
		errs := make([]error, len(paths))
		err := a.pool.do(func() error {
			if err := files.Distinct(paths); err != nil {
				return err
			}
			return a.claims.Reserve(id, paths, nil)
		})
		if err != nil {
			a.win.Update(func() { p.log(err.Error()); restoreOptions(p); a.release(p) })
			return
		}
		a.pool.each(len(paths), func(i int) {
			ds[i], errs[i] = readDoc(paths[i], id, verify, clean, priority, fields)
		})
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
	if len(p.docs) == 0 || !p.begin() {
		return
	}
	docs, priority, fields := slices.Clone(p.docs), p.priority, ts.Components(p.fields)
	go func() {
		orders, errs := make([][]int, len(docs)), make([]error, len(docs))
		a.pool.each(len(docs), func(i int) {
			orders[i], errs[i] = ts.SortOrder(docs[i].scan.Names, priority == "网络名", fields)
		})
		a.win.Update(func() {
			defer a.release(p)
			for _, err := range errs {
				if err != nil {
					p.log(err.Error())
					return
				}
			}
			for i, d := range docs {
				d.order = orders[i]
			}
			p.resetLists()
			p.log("已按" + priority + "重新排列所有文件")
		})
	}()
}
func (a *App) openCSV(p *page) {
	paths := a.pick(p, "加载关键词 CSV", "csv", "CSV 文件", p.directory(), false)
	if len(paths) == 0 || !p.begin() {
		return
	}
	path := paths[0]
	go func() {
		var text string
		e := a.pool.do(func() error {
			if e := a.claims.Reserve(p.id, paths, nil); e != nil {
				return e
			}
			var err error
			text, err = jobs.ReadCSV(path)
			return err
		})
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
			p.log("请先点「" + loadSParams + "」选择文件，以确定新 CSV 的保存目录")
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
	if !p.begin() {
		return
	}
	text := p.keywords
	go func() {
		e := a.pool.do(func() error {
			if e := a.claims.Reserve(p.id, nil, []string{path}); e != nil {
				return e
			}
			return jobs.SaveCSV(path, text, dirs)
		})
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
