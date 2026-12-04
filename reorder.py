import re
from dataclasses import dataclass
from pathlib import Path
import tkinter as tk
from tkinter import ttk, scrolledtext

from runtime_jobs import default_exe, bin_dirs, cleanup_command
from window_ui import prompt, divider, journal
from windows_files import open_files
from port_conversion import stamp
from port_names import component_pattern, sort_fields


def natural(value):
    return (not value, tuple((1, int(part)) if part.isascii() and part.isdecimal() else (0, part.casefold())
                             for part in re.findall(r'[0-9]+|[^0-9]+', value)))


@dataclass
class Document:
    path: Path
    signature: tuple
    names: tuple
    warnings: list
    order: list

    def sorted_order(self, priority, components=None):
        def key(i):
            comp, net = sort_fields(self.names[i], i+1, components)
            pair = natural(comp), natural(net)
            return pair if priority == '器件名' else pair[::-1]
        return sorted(range(len(self.names)), key=key)

    @property
    def output(self):
        return self.path.with_stem(self.path.stem + '_reorderport')


def prepare(doc, order, checked_target):
    if stamp(doc.path.stat()) != doc.signature:
        raise ValueError(f'{doc.path.name} 已变化，请重新加载。')
    if sorted(order) != list(range(len(doc.names))) or len(set(doc.names)) != len(order):
        raise ValueError(f'{doc.path.name} 端口顺序不完整或完整名重复，无法唯一指定端口。')
    path = str(doc.path)
    output = str(checked_target(doc.output, {doc.path.parent}))
    sidecar = checked_target(doc.output.with_suffix(".ckt"), {doc.path.parent})
    names = [doc.names[i] for i in order]
    options = dict(Network=path, FileName=output, CurveFileType='TouchStone', MatrixType='S', MatrixDataType='RI', FreqUnit='HZ')
    return '\n'.join([f'curvedb.load_curve_files([{path!r}])', 'try:',
        f'    network = curvedb.find_network({path!r})', f'    network.set_matrix_port_rearrangement({{"SingleMode": {names!r}}})',
        f'    _portcut_before_save({output!r})', f'    curvedb.save_curve({options!r})', f'    if curvedb.find_network({output!r}):',
        f'        curvedb.close_curve_files([{output!r}])', 'finally:', f'    curvedb.close_curve_files([{path!r}])', cleanup_command(output, sidecar)])


class ReorderPage:
    def __init__(self, root, service, scan, target):
        self.root, self.service, self.scan, self.target = root, service, scan, target
        self.docs = []; self.drag_index = None
        self.exe = tk.StringVar(root, default_exe()); self.priority = tk.StringVar(root, '器件名')
        self.visible = tk.BooleanVar(root); self.close = tk.BooleanVar(root, True)
        root.columnconfigure(0, weight=1); root.rowconfigure(3, weight=1)
        bar = ttk.Frame(root, padding=8); bar.grid(row=0, sticky='ew'); bar.columnconfigure(1, weight=1)
        ttk.Button(bar, text='选择Cadence执行程序', command=self.choose_exe).grid(row=0, column=0, sticky='w')
        ttk.Entry(bar, textvariable=self.exe).grid(row=0, column=1, columnspan=2, sticky='ew')
        self.load = ttk.Button(bar, text='加载S参数文件', command=self.choose); self.load.grid(row=1, column=0, pady=(5,0))
        self.picker = ttk.Combobox(bar, state='readonly'); self.picker.grid(row=1,column=1,sticky='ew'); self.picker.bind('<<ComboboxSelected>>',self.render)
        self.start = ttk.Button(bar, text='开始调整', command=self.run, state='disabled'); self.start.grid(row=1,column=2)
        options = ttk.LabelFrame(root,text='开发调试',padding=4); options.grid(row=1,sticky='w',padx=8)
        auto = ttk.Checkbutton(options,text='自动关闭GUI',variable=self.close,state='disabled')
        ttk.Checkbutton(options,text='显示GUI',variable=self.visible,command=lambda: auto.configure(state='normal' if self.visible.get() else 'disabled')).pack(side='left'); auto.pack(side='left')
        row = ttk.Frame(root,padding=8); row.grid(row=2,sticky='w'); ttk.Label(row,text='排序优先级').pack(side='left')
        self.radios = []
        for label in ('器件名','网络名'):
            radio = ttk.Radiobutton(row,text=label,value=label,variable=self.priority,command=self.sort); radio.pack(side='left'); self.radios.append(radio)
        ttk.Label(row,text='器件字段（逗号分隔）').pack(side='left', padx=(12,2))
        self.components = tk.StringVar(root, 'BGA,DIE')
        self.field_entry = ttk.Entry(row,textvariable=self.components,width=20)
        self.field_entry.pack(side='left'); self.field_entry.bind('<Return>',lambda _: self.sort())
        self.apply = ttk.Button(row,text='应用',command=self.sort); self.apply.pack(side='left')
        body = divider(root, 'vertical'); body.grid(row=3, sticky='nsew', padx=8, pady=4)
        lists = divider(body, 'horizontal'); body.add(lists, minsize=75, stretch='always')
        self.boxes = []
        for label in ('原始端口顺序','调整后端口顺序（可上下拖动）'):
            pane = ttk.LabelFrame(lists,text=label); lists.add(pane,width=250,minsize=65,stretch='always')
            pane.columnconfigure(0,weight=1); pane.rowconfigure(0,weight=1)
            box = tk.Listbox(pane,width=1,exportselection=False); box.grid(row=0,column=0,sticky='nsew')
            for axis,orient in enumerate(('horizontal','vertical')):
                scroll = ttk.Scrollbar(pane,orient=orient,command=(box.xview,box.yview)[axis]); scroll.grid(row=1-axis,column=axis,sticky=('ew','ns')[axis]); box.configure(**{('xscrollcommand','yscrollcommand')[axis]:scroll.set})
            self.boxes.append(box)
        right = self.boxes[1]; right.bind('<ButtonPress-1>',self.begin_drag); right.bind('<B1-Motion>',self.move); right.bind('<ButtonRelease-1>',lambda _: setattr(self,'drag_index',None))
        footer = ttk.Frame(body); body.add(footer, minsize=65, stretch='always')
        self.log = journal(footer); service.viewer = self

    def display(self, text, level):
        box = self.log
        box.configure(state='normal'); box.insert('end',text+'\n'); box.see('end'); box.configure(state='disabled')

    def hold(self, busy):
        self.service.busy = busy
        for w in (self.load,self.field_entry,self.apply,*self.radios): w.configure(state='disabled' if busy else 'normal')
        self.start.configure(state='disabled' if busy or not self.docs else 'normal'); self.drag_index = None

    def select(self,title,folder,label,pattern,multi=False):
        try: return open_files(self.root,title,str(folder),label,pattern,multiple=multi)
        except (ValueError,OSError) as e: prompt(self.root,title,str(e)); return []

    def choose_exe(self):
        folder = next((p for p in [Path(self.exe.get()).parent,*bin_dirs()] if p.is_absolute() and p.is_dir()),Path.cwd())
        paths = self.select('选择 Cadence 程序',folder,'应用程序','*.exe')
        if paths: self.exe.set(paths[0])

    def choose(self):
        paths = self.select('加载S参数文件',self.docs[0].path.parent if self.docs else Path.cwd(),'S 参数文件','*.s*p',True)
        if not paths: return
        priority = self.priority.get(); components = component_pattern(self.components.get()); self.hold(True)
        def read(path):
            p = Path(path).resolve(strict=True); signature = stamp(p.stat()); scan = self.scan(p)
            if stamp(p.stat()) != signature: raise ValueError('读取期间文件发生变化')
            doc = Document(p,signature,tuple(scan.names),list(scan.notes),[])
            doc.order = doc.sorted_order(priority, components); return doc
        def ready(results):
            self.docs = []
            for path, result in zip(paths,results):
                if isinstance(result,Exception): self.service.record(f'{path}：{result}'); continue
                self.docs.append(result)
                for msg in result.warnings: self.service.record(f'{result.path.name}：{msg}')
            self.picker.configure(values=[str(d.path) for d in self.docs]); self.picker.set('')
            if self.docs: self.picker.current(0)
            self.hold(False); self.render()
        self.service.batch(self.root,paths,read,ready,self.service.record)

    def render(self,event=None):
        self.drag_index = None
        for box in self.boxes: box.delete(0,'end')
        if self.docs:
            doc = self.docs[self.picker.current()]; self.boxes[0].insert('end',*doc.names); self.boxes[1].insert('end',*(doc.names[i] for i in doc.order))

    def sort(self):
        if not self.docs: return
        self.hold(True); priority = self.priority.get(); components = component_pattern(self.components.get())
        def ready(results):
            for doc, order in zip(self.docs,results):
                if isinstance(order,Exception): self.service.record(str(order))
                else: doc.order = order
            self.hold(False); self.render()
        self.service.batch(self.root,self.docs,lambda d:d.sorted_order(priority, components),ready,lambda _:None)

    def begin_drag(self,event):
        if self.docs and not self.service.busy: self.drag_index = event.widget.nearest(event.y)

    def move(self,event):
        if self.drag_index is None: return 'break'
        box = event.widget
        if event.y<0 or event.y>=box.winfo_height(): box.yview_scroll(-1 if event.y<0 else 1,'units')
        index = box.nearest(event.y); old = self.drag_index
        if index != old:
            doc = self.docs[self.picker.current()]; item = doc.order.pop(old); doc.order.insert(index,item)
            box.delete(old); box.insert(index,doc.names[item]); box.selection_clear(0,'end'); box.selection_set(index); self.drag_index=index
        return 'break'

    def run(self):
        exe = Path(self.exe.get().strip().strip('"'))
        if not exe.is_absolute() or not exe.is_file() or exe.suffix.lower()!='.exe':
            self.service.record('请选择有效的 Cadence 执行程序。'); return
        inputs = [d.path for d in self.docs]; outputs = [d.output for d in self.docs]
        if len(set(inputs+outputs)) != 2*len(inputs):
            self.service.record('输入文件或输出目标重名。'); return
        sidecars = [p.with_suffix('.ckt') for p in outputs]
        if len(set(sidecars)) != len(sidecars):
            self.service.record('多个结果对应同一个 .ckt，无法开始调整。'); return
        self.service.record(f'开始准备 {len(inputs)} 个文件')
        try: self.service.reserve(reads=inputs,writes=outputs + sidecars)
        except (OSError, ValueError) as exc: self.service.record(str(exc)); return
        visible = self.visible.get(); close = visible and self.close.get(); self.hold(True)
        def finish(_): self.service.release(); self.hold(False)
        def ready(results):
            if any(isinstance(r,Exception) for r in results):
                for r in results:
                    if isinstance(r,Exception): self.service.record(str(r))
                finish(None); return
            code = ['import curvedb', 'import os']
            for p, block in zip(inputs,results):
                code.extend([f'_portcut_progress({("Reordering " + p.name)!r})',block])
            if close:
                get_exit = 'try:\n    sigrity\nexcept NameError:\n    import sigrity'
                code.extend([get_exit,'_portcut_closing()','sigrity.exit(False)'])
            self.service.run_cadence(self.root,str(exe),visible,'\n'.join(code),self.service.record,finish)
        self.service.batch(self.root,[(d,tuple(d.order)) for d in self.docs], lambda job:prepare(*job,self.target),ready,lambda _:None)
