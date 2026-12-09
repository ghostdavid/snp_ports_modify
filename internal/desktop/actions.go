package desktop

import (
	"context"
	"fmt"
	"os"
	"path/filepath"
	"slices"
	"snp_ports_modify_go/internal/cadence"
	"snp_ports_modify_go/internal/files"
	"snp_ports_modify_go/internal/jobs"
	ts "snp_ports_modify_go/internal/touchstone"
	"strings"
)

func (a *App) convert(p *page) {
	if p.busy {
		return
	}
	var targets, lines []string
	var work []*document
	for i, d := range p.docs {
		v := d.preview
		action := "跳过"
		if v.Mode != ts.NoChange {
			if e := v.CheckDraft(d.draft); e != nil {
				p.selected = i
				p.choice = d.label
				p.log(e.Error())
				a.notify("请检查草稿", e.Error())
				return
			}
			backup := files.Backup(d.path)
			if e := files.CheckTarget(backup); e != nil {
				p.log(e.Error())
				return
			}
			if _, e := os.Lstat(backup); e == nil {
				action = "直接替换，保留已有 " + filepath.Base(backup)
			} else if os.IsNotExist(e) {
				action = "原件改名为 " + filepath.Base(backup)
			} else {
				p.log(e.Error())
				return
			}
			targets = append(targets, backup)
			work = append(work, d)
		}
		lines = append(lines, fmt.Sprintf("%s\n%s\n%s", d.path, action, v.Note))
	}
	if len(work) == 0 {
		return
	}
	paths := p.paths()
	if e := files.Distinct(append(slices.Clone(paths), targets...)); e != nil {
		p.log(e.Error())
		return
	}
	for _, d := range work {
		targets = append(targets, d.path)
	}
	if !a.hold(p, paths, targets) {
		return
	}
	if !a.confirm("确认转换", strings.Join(lines, "\n\n"), "确认写回") {
		p.log("已取消转换")
		a.release(p)
		return
	}
	go func() {
		done := 0
		notes := []string{}
		var err error
		for _, d := range work {
			var backup bool
			backup, err = d.preview.Write(d.draft)
			if err != nil {
				err = fmt.Errorf("%s：%w", d.path, err)
				break
			}
			done++
			state := "保留已有备份"
			if backup {
				state = "已保留原件：" + filepath.Base(files.Backup(d.path))
			}
			notes = append(notes, fmt.Sprintf("已写入 %d/%d：%s；%s", done, len(work), filepath.Base(d.path), state))
		}
		a.win.Update(func() {
			defer a.release(p)
			for i, d := range work[:done] {
				d.preview.Mode = ts.NoChange
				d.preview.Text = d.draft
				d.preview.Note = "已写入（只读）"
				p.log(notes[i])
			}
			if err != nil {
				p.selected = slices.Index(p.docs, work[done])
				p.choice = p.current().label
				p.log("处理已停止：" + err.Error())
			} else {
				p.log(fmt.Sprintf("转换完成：%d 个文件", done))
			}
		})
	}()
}
func (a *App) run(p *page) {
	if p.busy || len(p.docs) == 0 {
		return
	}
	exe := strings.Trim(strings.TrimSpace(p.exe), `"`)
	if e := cadence.ValidExe(exe); e != nil {
		p.log(e.Error())
		return
	}
	groups := jobs.Group(p.keywords)
	if p.id == 1 && len(groups) == 0 {
		p.log("请先输入检索关键词")
		return
	}
	var selected []int
	if p.id == 2 {
		for i := range p.chosen.All() {
			selected = append(selected, i)
		}
		if len(selected) == 0 {
			p.log("请至少选择一个端口")
			return
		}
	}
	inputs := slices.Clone(p.inputs)
	if !a.hold(p, inputs, nil) {
		return
	}
	id, hit, miss, matchCase, visible, closeGUI := p.id, p.hit, p.miss, p.matchCase, p.visible, p.visible && p.auto
	ds := slices.Clone(p.docs)
	orders := make([][]int, len(ds))
	for i, d := range ds {
		orders[i] = slices.Clone(d.order)
	}
	p.log("正在核对输入及整批输出路径")
	go func() {
		plan := jobs.Plan{Close: closeGUI}
		var logs []string
		var err error
		for i, d := range ds {
			var j jobs.Job
			var notes []string
			if err = d.scan.Stamp.Check(d.path); err != nil {
				break
			}
			switch id {
			case 1:
				j, notes, err = jobs.Keywords(d.scan, groups, hit, miss, matchCase)
				for _, line := range notes {
					logs = append(logs, filepath.Base(d.path)+"："+line)
				}
			case 2:
				j, err = jobs.Free(d.scan, selected, hit, miss)
			case 3:
				j, err = jobs.Reorder(d.scan, orders[i])
			}
			if err != nil {
				break
			}
			if len(j.Outputs) > 0 {
				plan.Jobs = append(plan.Jobs, j)
			}
		}
		var targets []string
		if err == nil {
			targets, err = plan.Check(inputs)
		}
		a.win.Update(func() {
			for _, s := range logs {
				p.log(s)
			}
			if err != nil {
				p.log(err.Error())
				a.release(p)
				return
			}
			if e := a.claims.Reserve(id, nil, targets); e != nil {
				p.log(e.Error())
				a.release(p)
				return
			}
			if id == 2 {
				out := plan.Jobs[0].Outputs[0].File
				if _, e := os.Stat(out); e == nil && !a.confirm("覆盖已有裁切结果？", out, "覆盖结果") {
					p.log("已取消覆盖")
					a.release(p)
					return
				}
			}
			ctx, cancel := context.WithCancel(context.Background())
			p.stop = cancel
			go func() {
				defer cancel()
				_, e := plan.Check(inputs)
				if e == nil {
					e = cadence.Run(ctx, exe, visible, plan, func(msg string) { a.win.Update(func() { p.log(clipLog(msg)) }) })
				}
				a.win.Update(func() {
					if e != nil {
						p.log("任务未完成：" + e.Error())
					}
					a.release(p)
				})
			}()
		})
	}()
}
