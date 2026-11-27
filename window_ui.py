import ctypes as c
from ctypes import wintypes as w
import tkinter as tk
from tkinter import ttk, scrolledtext


def work_area(hwnd):
    class Info(c.Structure):
        _fields_ = [('size', w.DWORD), ('screen', w.RECT), ('work', w.RECT), ('flags', w.DWORD)]
    api = c.windll.user32
    api.MonitorFromWindow.argtypes = [w.HWND, w.DWORD]
    api.MonitorFromWindow.restype = w.HANDLE
    info = Info(size=c.sizeof(Info))
    if not api.GetMonitorInfoW(w.HANDLE(api.MonitorFromWindow(hwnd, 2)), c.byref(info)):
        raise c.WinError()
    r = info.work
    return r.left, r.top, r.right-r.left, r.bottom-r.top


def center_native(hwnd, owner):
    x, y, width, height = work_area(owner)
    rect = w.RECT()
    api = c.windll.user32
    if api.GetWindowRect(w.HWND(hwnd), c.byref(rect)):
        api.SetWindowPos(w.HWND(hwnd), None, x+(width-rect.right+rect.left)//2,
                         y+(height-rect.bottom+rect.top)//2, 0, 0, 0x15)


def center(window, owner=None, reference=None, min_width=0):
    window.update_idletasks()
    x,y,sw,sh = work_area((owner or window).winfo_id())
    if reference:
        scale = min(sw / 2560, sh / 1400)
        width = max(min_width, round(reference[0] * scale))
        height = round(reference[1] * scale)
    else:
        width, height = window.winfo_reqwidth(), window.winfo_reqheight()
    width, height = min(sw-24, width), min(sh-56, height)
    window.geometry(f'{width}x{height}+{x+(sw-width)//2}+{y+(sh-height)//2}')


def prompt(owner, title, message, accept=None, large=False):
    dialog = tk.Toplevel(owner); dialog.withdraw(); dialog.transient(owner.winfo_toplevel()); dialog.title(title)
    if large:
        details = scrolledtext.ScrolledText(dialog, width=68, height=min(16, max(6, message.count('\n')+2)),
                                            wrap='word', padx=10, pady=8, font=('Microsoft YaHei', 11))
        details.insert('1.0', message); details.configure(state='disabled')
        details.pack(fill='both', expand=True, padx=10, pady=10)
    else:
        ttk.Label(dialog, text=message, wraplength=620, justify='left', padding=18,
                  font=('Microsoft YaHei', 11)).pack()
    actions = ttk.Frame(dialog, padding=(12,0,12,12)); actions.pack(side='bottom', anchor='e', before=dialog.winfo_children()[0])
    result = False
    def ok():
        nonlocal result
        result = True; dialog.destroy()
    if accept: ttk.Button(actions,text=accept,command=ok).pack(side='left',padx=5)
    cancel = ttk.Button(actions,text='取消' if accept else '确定',command=dialog.destroy)
    cancel.pack(side='left'); dialog.bind('<Escape>',lambda e: dialog.destroy())
    center(dialog,owner); dialog.deiconify(); prev=dialog.grab_current(); dialog.grab_set(); cancel.focus_set()
    dialog.wait_window()
    if prev and prev.winfo_exists(): prev.grab_set()
    return result


def divider(parent, orient):
    return tk.PanedWindow(parent, orient=orient, sashwidth=7, sashrelief='raised', bd=0)


def journal(parent, title='状态日志'):
    pane = ttk.LabelFrame(parent, text=title)
    pane.pack(fill='both', expand=True)
    pane.columnconfigure(0, weight=1); pane.rowconfigure(0, weight=1)
    box = tk.Text(pane, height=5, width=1, wrap='none', bg='black', fg='#dddddd', state='disabled', font=('Consolas', 9))
    box.grid(row=0, column=0, sticky='nsew')
    xbar = ttk.Scrollbar(pane, orient='horizontal', command=box.xview)
    ybar = ttk.Scrollbar(pane, orient='vertical', command=box.yview)
    xbar.grid(row=1, column=0, sticky='ew'); ybar.grid(row=0, column=1, sticky='ns')
    box.configure(xscrollcommand=xbar.set, yscrollcommand=ybar.set)
    return box


def rewrite_tool(owner, open_files, service):
    from pathlib import Path
    from port_conversion import inspect, replace_header
    top = owner
    top.columnconfigure(0,weight=1); top.rowconfigure(2,weight=1)
    previews = []; drafts = {}; current = -1
    matrix = tk.BooleanVar(top, False)
    clean = tk.BooleanVar(top, False)
    applied = (False, False)
    def options_enabled():
        single = len(previews) == 1
        switch.configure(state='normal' if single else 'disabled')
        cleaner.configure(state='normal' if single and previews[0].scan.vendor == 'cadence' else 'disabled')
    def log(text):
        service.record('S参数端口注释转换：' + text)
        history.configure(state='normal'); history.insert('end', text+'\n'); history.see('end'); history.configure(state='disabled')
    def details(p):
        return '\n'.join(filter(None, (p.note, *(f'警告：{msg}' for msg in getattr(p, 'warnings', ())))))
    def notice(owner,title,message,*args):
        log(title + '：' + message)
        result = prompt(owner,title,message,*args)
        if args: log('已确认覆盖' if result else '已取消覆盖')
        return result
    def remember():
        if current >= 0 and previews[current].mode == 'convert':
            text = right.get('1.0','end-1c')
            if text != drafts.get(current,previews[current].text): log(f'已编辑 {previews[current].path.name} 的转换内容')
            drafts[current] = text
    def toggle():
        if not previews: return
        remember()
        try: load([p.path for p in previews], keep=True)
        except (ValueError,OSError) as e:
            matrix.set(applied[0]); clean.set(applied[1]); notice(top,'无法切换读取模式',str(e))
    def choose():
        try:
            files = open_files(top, '选择 S 参数文件', str(previews[current].path.parent if previews else Path.cwd()), 'S 参数文件', '*.s*p', multiple=True)
            if files: load(files)
            else: log('已取消选择文件')
        except (OSError, ValueError) as e:
            notice(top,'无法打开文件',str(e))
    def load(files, keep=False):
        nonlocal previews, current
        total = len(files)
        read_matrix = total == 1 and matrix.get()
        clean_data = keep and total == 1 and clean.get()
        for widget in (path, switch, cleaner, start, picker): widget.configure(state='disabled')
        def work(filename):
            def progress(text): service.messages.put((top, log, f'{Path(filename).name}：{text}'))
            return inspect(filename, read_matrix=read_matrix, clean_data=clean_data, progress=progress)
        def ready(batch):
            nonlocal previews, current, applied
            errors = [f'{name}：{item}' for name,item in zip(files,batch) if isinstance(item,Exception)]
            path.configure(state='normal')
            picker.configure(state='readonly')
            if errors:
                matrix.set(applied[0]); clean.set(applied[1]); options_enabled()
                start.configure(state='normal' if any(p.mode!='none' for p in previews) else 'disabled')
                if previews and previews[current].mode=='convert': right.configure(state='normal')
                notice(top,'无法读取文件','\n'.join(errors)); return
            if not keep or batch[0].stamp != previews[0].stamp: drafts.clear()
            previews = batch; current = -1
            applied = (read_matrix, clean_data)
            matrix.set(read_matrix); clean.set(clean_data); options_enabled()
            if total > 1:
                for p in batch: log(f'{p.path}：{details(p)}')
            picker.configure(values=[f'{i+1}. {p.path.name}' for i,p in enumerate(batch)])
            picker.current(0); show()
        right.configure(state='disabled')
        log(f'开始读取 {total} 个文件；首频点核验：{"是" if read_matrix else "否"}；数据段注释清理：{"是" if clean_data else "否"}')
        service.batch(top, files, work, ready, log)
    def show(event=None):
        nonlocal current
        remember(); current = picker.current(); new = previews[current]
        log(f'预览 {new.path}（{current+1}/{len(previews)}）')
        for box,text in ((left,new.original),(right,drafts.get(current,new.text))):
            box.configure(state='normal'); box.delete('1.0','end'); box.insert('1.0',text); box.edit_reset()
        left.configure(state='disabled'); start.configure(state='normal')
        caption.set('Cadence 标准格式（可编辑）' if new.mode == 'convert' else '处理结果（只读）')
        summary.set(details(new))
        if new.mode != 'convert': right.configure(state='disabled')
    controls = ttk.Frame(top); controls.grid(row=0,columnspan=2,sticky='ew',padx=8,pady=8)
    controls.columnconfigure(1,weight=1)
    path = ttk.Button(controls,text='加载S参数文件',command=choose); path.grid(row=0,column=0)
    picker = ttk.Combobox(controls,state='readonly'); picker.grid(row=0,column=1,sticky='ew')
    picker.bind('<<ComboboxSelected>>',show)
    options = ttk.Frame(controls); options.grid(row=1,column=0,columnspan=3,sticky='w',pady=(4,0))
    switch = ttk.Checkbutton(options,text='核验首频点（只读）',variable=matrix,command=toggle,state='disabled')
    cleaner = ttk.Checkbutton(options,text='清理数据段整行注释（仅单个 Cadence 文件）',variable=clean,command=toggle,state='disabled')
    switch.pack(side='left'); cleaner.pack(side='left',padx=8)
    summary = tk.StringVar(top)
    note = ttk.Label(top,textvariable=summary,justify='left',foreground='#864300',wraplength=680)
    note.grid(row=1,column=0,sticky='ew',padx=8)
    note.bind('<Configure>',lambda e: note.configure(wraplength=max(1,e.width-4)))
    stack = divider(top,'vertical'); stack.grid(row=2,column=0,sticky='nsew',padx=6,pady=4)
    split = divider(stack,'horizontal'); stack.add(split,stretch='always',minsize=70)
    records = ttk.Frame(stack); stack.add(records,stretch='never',minsize=54)
    history = journal(records,'操作记录')
    panes=[]
    caption = tk.StringVar(top, '处理结果')
    for col in range(2):
        pane = ttk.Frame(split); split.add(pane,width=320,minsize=90,stretch='always')
        label = ttk.Label(pane,textvariable=caption) if col else ttk.Label(pane,text='原始注释（只读）')
        label.pack(anchor='w')
        box=scrolledtext.ScrolledText(pane,width=48,height=20,wrap='none',undo=bool(col),state='disabled')
        bar = ttk.Scrollbar(pane,orient='horizontal',command=box.xview)
        box.configure(xscrollcommand=bar.set)
        bar.pack(side='bottom',fill='x'); box.pack(fill='both',expand=True); panes.append(box)
    left,right=panes
    def save():
        from port_conversion import validated_lines
        remember()
        jobs = [(i,p,drafts.get(i,p.text)) for i,p in enumerate(previews) if p.mode != 'none']
        if not jobs:
            notice(top,'无需处理','没有可转换或可精简的内容。'); return
        for i,p,text in jobs:
            if p.mode == 'convert':
                try: validated_lines(p,text)
                except ValueError as e:
                    picker.current(i); show(); notice(top,'请检查转换内容',f'{p.path.name}\n{e}'); return
        skipped = len(previews) - len(jobs)
        target = jobs[0][1].path.name if len(previews)==1 else f'覆盖 {len(jobs)} 个文件，跳过 {skipped} 个文件'
        report = '\n\n'.join(f'{i+1}. {p.path}（{"跳过" if p.mode == "none" else "覆盖"}）\n{details(p)}'
                             for i,p in enumerate(previews))
        if not notice(top,'确认覆盖原文件',f'{target}\n原文件将被覆盖，请先备份。\n\n{report}','确认覆盖',True): return
        try: service.reserve(writes=[p.path for _, p, _ in jobs])
        except (OSError, ValueError) as e:
            notice(top, '文件占用', str(e)); return
        service.busy = True
        for widget in (path, switch, cleaner, start, picker, right): widget.configure(state='disabled')
        def commit(_):
            for done, (_, preview, content) in enumerate(jobs):
                try: replace_header(preview, content)
                except Exception as exc: return done, f'{preview.path.name}：{exc}'
                service.messages.put((top, log, f'已写入 {done+1}/{len(jobs)}：{preview.path.name}'))
            return len(jobs), ''
        def complete(results):
            service.release(); service.busy = False
            done, error = results[0] if not isinstance(results[0], Exception) else (0,str(results[0]))
            for i,p,text in jobs[:done]:
                p.mode = 'none'; p.note = '已写入（只读）'; p.text = text; drafts.pop(i,None)
            path.configure(state='normal'); picker.configure(state='readonly')
            options_enabled()
            if error: picker.current(jobs[done][0])
            show()
            if not error: start.configure(state='disabled')
            notice(top,'处理已停止' if error else '处理完成', f'已写入 {done} 个文件。' + error)
        service.batch(top, [None], commit, complete, lambda _: None)
    start=ttk.Button(controls,text='开始转换',command=save,state='disabled'); start.grid(row=0,column=2)


    return top
