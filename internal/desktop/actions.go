package desktop

import (
	"context"
	"fmt"
	"os"
	"path/filepath"
	"slices"
	"strings"

	"snp_ports_modify_go/internal/cadence"
	"snp_ports_modify_go/internal/files"
	"snp_ports_modify_go/internal/jobs"
	ts "snp_ports_modify_go/internal/touchstone"
)

type conversion struct {
	doc      *document
	draft    string
	err      error
	badDraft bool
}

func (c *conversion) check() {
	d := c.doc
	if d.preview.Mode == ts.NoChange {
		return
	}
	if c.err = d.preview.CheckDraft(c.draft); c.err != nil {
		c.badDraft = true
		return
	}
	c.err = files.CheckTarget(files.Backup(d.path))
}

func (a *App) convert(p *page) {
	if !p.hasWork() || !p.begin() {
		return
	}
	paths := p.paths()
	checks := make([]conversion, len(p.docs))
	for i, d := range p.docs {
		checks[i] = conversion{doc: d, draft: d.draft}
	}
	go func() {
		a.pool.each(len(checks), func(i int) { checks[i].check() })
		var work []conversion
		var backups []string
		var err error
		badDraft := -1
		for i, c := range checks {
			if err = c.err; err != nil {
				if c.badDraft {
					badDraft = i
				}
				break
			}
			if c.doc.preview.Mode != ts.NoChange {
				work = append(work, c)
				backups = append(backups, files.Backup(c.doc.path))
			}
		}
		if err == nil {
			err = a.pool.do(func() error {
				if e := files.Distinct(append(slices.Clone(paths), backups...)); e != nil {
					return e
				}
				writes := backups
				for _, c := range work {
					writes = append(writes, c.doc.path)
				}
				return a.claims.Reserve(p.id, paths, writes)
			})
		}
		a.win.Update(func() {
			if err != nil {
				p.log(err.Error())
				if badDraft >= 0 {
					p.selected, p.choice = badDraft, checks[badDraft].doc.label
					a.notify("请检查草稿", err.Error())
				}
				a.release(p)
				return
			}
			if !a.confirm("确认转换", "首次转换时，原文件名会在扩展名前追加 _backup；已有备份不会被覆盖。", "确认写回") {
				p.log("已取消转换")
				a.release(p)
				return
			}
			go a.writeConversions(p, work)
		})
	}()
}

func (a *App) writeConversions(p *page, work []conversion) {
	var notes []string
	var err error
	for i, c := range work {
		var backup bool
		err = a.pool.do(func() error {
			var e error
			backup, e = c.doc.preview.Write(c.draft)
			return e
		})
		if err != nil {
			err = fmt.Errorf("%s：%w", c.doc.path, err)
			break
		}
		state := "保留已有备份"
		if backup {
			state = "已保留原件：" + filepath.Base(files.Backup(c.doc.path))
		}
		notes = append(notes, fmt.Sprintf("已写入 %d/%d：%s；%s", i+1, len(work), filepath.Base(c.doc.path), state))
	}
	a.win.Update(func() {
		defer a.release(p)
		for i, note := range notes {
			c := work[i]
			c.doc.preview.Mode = ts.NoChange
			c.doc.preview.Text = c.draft
			c.doc.preview.Note = "已写入（只读）"
			p.log(note)
		}
		if err != nil {
			p.selected = slices.Index(p.docs, work[len(notes)].doc)
			p.choice = p.current().label
			p.log("处理已停止：" + err.Error())
		} else {
			p.log(fmt.Sprintf("转换完成：%d 个文件", len(notes)))
		}
	})
}

func (a *App) run(p *page) {
	if p.busy || len(p.docs) == 0 {
		return
	}
	opts := a.settings.Options
	opts.Exe = strings.Trim(strings.TrimSpace(opts.Exe), `"`)
	if err := cadence.ValidExe(opts.Exe); err != nil {
		p.log("请在「设置」中选择有效的 Cadence 执行程序")
		return
	}
	var selected []int
	if p.id == 2 {
		selected = slices.Collect(p.chosen.All())
		if len(selected) == 0 {
			p.log("请至少选择一个端口")
			return
		}
	}
	p.begin()
	inputs, ds := slices.Clone(p.inputs), slices.Clone(p.docs)
	id, keywords, hit, miss, matchCase := p.id, p.keywords, p.hit, p.miss, p.matchCase
	p.log("正在核对输入及整批输出路径")
	go func() {
		var groups [][]string
		err := a.pool.do(func() error {
			if id == 1 {
				groups = jobs.Group(keywords)
				if len(groups) == 0 {
					return fmt.Errorf("请先输入检索关键词")
				}
			}
			return a.claims.Reserve(id, inputs, nil)
		})
		var plan jobs.Plan
		var logs []string
		if err == nil {
			type result struct {
				job   jobs.Job
				notes []string
				err   error
			}
			results := make([]result, len(ds))
			a.pool.each(len(ds), func(i int) {
				d, r := ds[i], &results[i]
				if r.err = d.scan.Stamp.Check(d.path); r.err != nil {
					return
				}
				switch id {
				case 1:
					r.job, r.notes, r.err = jobs.Keywords(d.scan, groups, hit, miss, matchCase)
				case 2:
					r.job, r.err = jobs.Free(d.scan, selected, hit, miss)
				case 3:
					r.job, r.err = jobs.Reorder(d.scan, d.order)
				}
			})
			for i, r := range results {
				for _, line := range r.notes {
					logs = append(logs, filepath.Base(ds[i].path)+"："+line)
				}
				if err = r.err; err != nil {
					break
				}
				if len(r.job.Outputs) != 0 {
					plan.Jobs = append(plan.Jobs, r.job)
				}
			}
		}
		var overwrite string
		if err == nil {
			err = a.pool.do(func() error {
				targets, e := plan.Check(inputs)
				if e != nil {
					return e
				}
				if e = a.claims.Reserve(id, nil, targets); e != nil {
					return e
				}
				if id == 2 {
					out := plan.Jobs[0].Outputs[0].File
					if _, e := os.Stat(out); e == nil {
						overwrite = out
					} else if !os.IsNotExist(e) {
						return e
					}
				}
				return nil
			})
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
			if overwrite != "" && !a.confirm("覆盖已有裁切结果？", overwrite, "覆盖结果") {
				p.log("已取消覆盖")
				a.release(p)
				return
			}
			ctx, cancel := context.WithCancel(context.Background())
			p.stop = cancel
			go func() {
				defer cancel()
				var task cadence.Task
				e := a.pool.do(func() error {
					if _, e := plan.Check(inputs); e != nil {
						return e
					}
					var e error
					task, e = opts.Prepare(plan)
					return e
				})
				if e == nil && ctx.Err() == nil {
					e = task.Run(ctx, func(msg string) { a.win.Update(func() { p.log(clipLog(msg)) }) })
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
