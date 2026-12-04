import os
import re
import tempfile
from snp_scan import scan_file
from app_host import run_app
from runtime_jobs import bin_dirs, default_exe, cleanup_command
import tkinter as tk
from pathlib import Path
from tkinter import scrolledtext, ttk


from windows_files import open_files
from window_ui import journal, prompt


APP_TITLE = 'S参数端口批处理 for Cadence Sigrity v3.3.1'
APP_ID = 'snp_ports_modify'
PORT_STATES = ('Port', 'Open', 'Short', 'Port Ref Z')


def checked_target(path, directories):
    path = Path(path)
    if (path.parent.resolve(strict=True) not in directories or path.is_symlink()
            or path.is_junction() or os.path.isreserved(path.name)
            or (path.exists() and (not path.is_file() or path.stat().st_nlink != 1))):
        raise ValueError(f'不允许写入此路径：{path}')
    return path


# ============================================================
# 极简日志/进度窗口
# ============================================================
class AppRoot(tk.Tk):
    def readprofile(self, *args):
        # Do not execute Tcl/Python startup profiles from the user's home directory.
        pass


class LogWindow:
    def __init__(self, host, service):
        self.service = service
        self.root = host
        self.exe = tk.StringVar(self.root, default_exe())
        self.visible = tk.BooleanVar(self.root, False)
        self.auto_close = tk.BooleanVar(self.root, True)
        self.load_generation = 0
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(3, weight=1)
        self.csv_path = None
        self.baseline = ''
        self.sp_files = []
        buttons = ttk.Frame(self.root, padding=6)
        buttons.grid(row=1, column=0, sticky='ew')
        batch = ttk.LabelFrame(buttons, text='批量端口裁剪', padding=4)
        debug = ttk.LabelFrame(buttons, text='开发调试', padding=4)
        for i, group in enumerate((batch, debug)):
            group.grid(row=0, column=i, sticky='nsw', padx=3)
        options = ttk.Frame(debug)
        options.pack(anchor='w')
        actions = ttk.Frame(batch)
        actions.pack(anchor='w')
        for label, action in [('加载CSV文件', self.load_csv), ('保存检索关键词', self.save_csv),
                              ('加载S参数文件', self.load_sp)]:
            ttk.Button(actions, text=label, command=action).pack(side='left', padx=3)
        self.run_button = ttk.Button(actions, text='开始运行', command=self.generate)
        if service.busy: self.run_button.configure(state='disabled')
        self.run_button.pack(side='left', padx=3)
        program = ttk.Frame(self.root); program.grid(row=0, column=0, sticky='ew', padx=10, pady=(6,0))
        ttk.Button(program, text='选择Cadence执行程序', command=self.choose_exe).pack(side='left')
        entry = ttk.Entry(program, textvariable=self.exe)
        entry.pack(side='left', expand=True, fill='x')
        self.last_exe = self.exe.get()
        entry.bind('<FocusOut>', lambda _: self.record_exe())
        tips = ttk.LabelFrame(self.root, text='使用提示', padding=4)
        tips.grid(row=2, column=0, sticky='w', padx=10)
        hint = ttk.Label(tips, justify='left', text=(
            '1、同一行被检索命中的端口将裁剪至同一个文件中，不同行被检索命中的端口则裁剪至独立的不同文件中\n'
            '2、关键词匹配使用通配符，包含匹配需要在关键词前后加 * ，否则无法识别\n'
            r'3、软件自动识别本机Cadence执行程序路径，如果识别有误请手动指定。通常在安装盘符的 \Cadence\Sigrity[版本号]\tools\bin 目录下'))
        hint.pack(anchor='w')
        def wrap_hint(event):
            if event.widget is self.root:
                hint.configure(wraplength=max(1, event.width - 40))
        self.root.bind('<Configure>', wrap_hint, add='+')
        body = tk.PanedWindow(self.root, orient='vertical', sashwidth=7, sashrelief='raised', bd=0)
        body.grid(row=3, column=0, sticky='nsew', padx=10, pady=6)
        lists = tk.PanedWindow(body, orient='horizontal', sashwidth=7, sashrelief='raised', bd=0)
        body.add(lists, minsize=90, stretch='always')
        self.source = tk.StringVar(value='检索关键词')
        self.case_sensitive = tk.BooleanVar(value=False)
        for col in range(2):
            outer = ttk.Frame(lists); lists.add(outer, width=320, minsize=130, stretch='always')
            header = ttk.Frame(outer); header.pack(fill='x')
            if col == 0:
                ttk.Checkbutton(header, text='关键词区分大小写', variable=self.case_sensitive).pack(side='right', padx=4)
                ttk.Label(header, textvariable=self.source, width=1).pack(side='left', fill='x', expand=True)
            else:
                ttk.Label(header, text='已选S参数文件').pack(side='left')
            pane = ttk.Frame(outer); pane.pack(fill='both', expand=True)
            pane.columnconfigure(0, weight=1); pane.rowconfigure(0, weight=1)
            if col == 0:
                widget = self.editor = tk.Text(pane, height=16, width=42, wrap='none', undo=True)
            else:
                widget = self.paths = tk.Listbox(pane, height=16, width=42)
            widget.grid(row=0, column=0, sticky='nsew')
            xbar = ttk.Scrollbar(pane, orient='horizontal', command=widget.xview)
            ybar = ttk.Scrollbar(pane, orient='vertical', command=widget.yview)
            xbar.grid(row=1, column=0, sticky='ew')
            ybar.grid(row=0, column=1, sticky='ns')
            widget.configure(xscrollcommand=xbar.set, yscrollcommand=ybar.set)
        settings = ttk.Frame(batch, padding=(0, 4, 0, 0))
        settings.pack(anchor='w')
        self.hit = tk.StringVar(value='Port')
        self.miss = tk.StringVar(value='Open')
        for label, var in [('命中端口属性', self.hit), ('未命中端口属性', self.miss)]:
            ttk.Label(settings, text=label).pack(side='left', padx=4)
            ttk.Combobox(settings, textvariable=var, values=PORT_STATES, state='readonly', width=12).pack(side='left')

        ttk.Checkbutton(options, text='显示GUI', variable=self.visible,
                        command=lambda: close.configure(state='normal' if self.visible.get() else 'disabled')).grid(row=0,column=0,sticky='w')
        close = ttk.Checkbutton(options, text='自动关闭GUI', variable=self.auto_close, state='disabled')
        close.grid(row=0,column=1,sticky='w')
        footer = ttk.Frame(body)
        body.add(footer, minsize=68, stretch='always')
        self.log_text = journal(footer)
        for label,var in [('显示GUI',self.visible),('自动关闭GUI',self.auto_close),('关键词区分大小写',self.case_sensitive),('命中端口属性',self.hit),('未命中端口属性',self.miss)]:
            var.trace_add('write',lambda *_, name=label,v=var: self.log(f'{name}：{v.get()}'))
        self.log_text.configure(state=tk.DISABLED)

        # 日志颜色标签
        self.log_text.tag_config('info', foreground='#d4d4d4')
        self.log_text.tag_config('step', foreground='#569cd6')  # 蓝色
        self.log_text.tag_config('success', foreground='#6a9955')  # 绿色
        self.log_text.tag_config('skip', foreground='#d7ba7d')  # 橙黄
        self.log_text.tag_config('error', foreground='#f44747')  # 红色
        self.log_text.tag_config('file', foreground='#9cdcfe')  # 浅蓝

        service.viewer = self
        for msg, level in service.history: self.display(msg, level)
        self.last_keywords = self.text()
        self.editor.bind('<FocusOut>',lambda _: self.record_keywords())
        self.log('就绪')

    # ---------- 对外方法 ----------
    def log(self, msg, level='info'):
        self.service.record(msg,level)

    def display(self,msg,level):
        box = self.log_text
        box.configure(state='normal'); box.insert('end',msg+'\n',level); box.see('end'); box.configure(state='disabled')

    def set_status(self, text): self.log(text)

    def record_exe(self):
        if self.last_exe != self.exe.get():
            self.last_exe = self.exe.get(); self.log(f'Cadence 执行程序：{self.last_exe}')

    def record_keywords(self):
        if self.last_keywords != self.text():
            self.last_keywords = self.text(); self.log('已编辑检索关键词')

    def text(self):
        return self.editor.get('1.0', 'end-1c')

    def start_dir(self):
        return str(Path(self.sp_files[0]).parent) if self.sp_files else os.getcwd()

    def load_csv(self):
        if getattr(self, 'saving_csv', False):
            self.set_status('请等待当前 CSV 保存完成'); return
        action = '加载CSV文件'; self.log(action)
        try:
            paths = open_files(self.root, '加载CSV文件', self.start_dir(), 'CSV 文件', '*.csv')
            if not paths:
                self.log('已取消：' + action); return
            path = Path(paths[0]).resolve(strict=True)
            if path.suffix.lower() != '.csv':
                raise ValueError('请选择 CSV 文件')
            def read_csv(p):
                return '\n'.join(','.join(group) for group in parse_keywords(p.read_text(encoding='utf-8-sig')))
            self.csv_generation = getattr(self, 'csv_generation', 0) + 1
            generation = self.csv_generation
            def loaded(results):
                if generation != self.csv_generation: return
                if isinstance(results[0], Exception): self.set_status(f'加载失败：{results[0]}'); return
                self.apply_csv(path, results[0])
            self.service.batch(self.root, [path], read_csv, loaded, lambda _: None)
        except (ValueError, OSError) as e:
            self.set_status(f'加载失败：{e}')
            return

    def apply_csv(self, path, text):
        if self.text() != self.baseline:
            generation = self.csv_generation
            if not prompt(self.root, '加载CSV文件', '替换尚未保存的关键词？', '替换'):
                self.log('已取消替换关键词'); return
            if self.csv_generation != generation: return
        self.last_keywords = text
        self.editor.delete('1.0', 'end')
        self.editor.insert('1.0', text)
        self.editor.edit_reset()
        self.csv_path, self.baseline = path, text
        self.source.set(f'检索关键词：{path}')
        self.set_status('已加载 CSV，可编辑后运行')

    def save_csv(self):
        path = self.csv_path
        try:
            if path is None:
                if not self.sp_files:
                    self.set_status('请先加载 S 参数文件，以确定新 CSV 的保存目录')
                    return
                names = open_files(self.root, '保存检索关键词', self.start_dir(), 'CSV 文件', '*.csv', save_name='keywords.csv')
                if not names:
                    self.log('已取消保存关键词'); return
                path = Path(names[0])
                if not path.suffix:
                    path = path.with_suffix('.csv')
                if path.suffix.lower() != '.csv':
                    raise ValueError('文件扩展名必须为 .csv')
                path = checked_target(path, {Path(p).parent for p in self.sp_files})
            else:
                checked_target(path, {path.parent})
            text = self.text()
            if getattr(self, 'saving_csv', False): return
            self.csv_generation = getattr(self, 'csv_generation', 0) + 1
            self.saving_csv = True
            def write_csv(_):
                temp = None
                try:
                    with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8-sig', dir=path.parent, delete=False) as stream:
                        temp = Path(stream.name)
                        stream.writelines(','.join(group) + '\n' for group in parse_keywords(text))
                        stream.flush(); os.fsync(stream.fileno())
                    os.replace(temp, path)
                finally:
                    if temp is not None: temp.unlink(missing_ok=True)
            def saved(results):
                self.saving_csv = False
                if isinstance(results[0], Exception): self.set_status(f'保存失败：{results[0]}'); return
                self.csv_path, self.baseline = path, text
                self.source.set(f'检索关键词：{path}')
                self.set_status('已保存检索关键词')
            self.service.batch(self.root, [None], write_csv, saved, lambda _: None)
        except (ValueError, OSError) as e:
            self.set_status(f'保存失败：{e}')

    def load_sp(self):
        action = '加载S参数文件'; self.log(action)
        try:
            paths = open_files(self.root, '加载S参数文件', self.start_dir(), 'S 参数文件', '*.s*p', multiple=True)
            if not paths:
                self.log('已取消：' + action); return
            files = [Path(p).resolve(strict=True) for p in paths]
            if any(not p.is_file() or not re.fullmatch(r'\.s\d+p', p.suffix, re.I) for p in files):
                raise ValueError('请选择 .s数字p 文件')
        except (OSError, ValueError) as e:
            self.set_status(f'加载失败：{e}')
            return
        self.load_generation += 1
        generation = self.load_generation
        def ready(results):
            if generation != self.load_generation: return
            accepted = []
            for path, result in zip(files, results):
                if isinstance(result, Exception): self.log(f'{path.name}：{result}', 'error')
                else:
                    accepted.append(path)
                    for note in result.notes: self.log(f'{path.name}：{note}')
            self.show_files(accepted)
        self.show_files([])
        self.service.batch(self.root, files, validated_scan, ready, self.set_status)

    def show_files(self, files):
        self.sp_files = list(map(str, files))
        self.paths.delete(0, 'end')
        self.paths.insert('end', *(p.name for p in files))
        self.set_status(f'已选择 {len(files)} 个 S 参数文件')

    def choose_exe(self):
        directory = next((d for d in [Path(self.exe.get()).parent, *bin_dirs()] if d.is_absolute() and d.is_dir()), Path.cwd())
        try:
            paths = open_files(self.root, '选择 Cadence 程序', str(directory), '应用程序', '*.exe')
            if paths:
                self.exe.set(paths[0]); self.record_exe(); self.log(f'已选择执行程序：{paths[0]}')
            else: self.log('已取消选择执行程序')
        except (ValueError, OSError) as e: self.set_status(str(e))

    def generate(self):
        keywords = parse_keywords(self.text())
        if not keywords or not self.sp_files:
            self.set_status('请输入关键词' if not keywords else '请加载 S 参数文件')
            return
        run_main(self, self.sp_files, keywords, self.hit.get(), self.miss.get())

    def run(self):
        self.root.mainloop()


# ============================================================
# 业务逻辑
# ============================================================
def parse_keywords(text):
    groups = []
    for line in text.splitlines():
        group = [kw for part in re.split('[,，]', line) if (kw := part.strip().strip('"\'').strip())]
        if group:
            groups.append(group)
    return groups


def validated_scan(sp_path):
    scan = scan_file(sp_path, read_matrix=True)
    errors = list(scan.errors)
    if scan.vendor != 'cadence' or not scan.table_lines:
        errors.append('未找到有明确边界的 Cadence 主表。')
    elif not scan.count or scan.count != len(scan.names) or len(scan.table_lines) != scan.count:
        errors.append('后缀与主表数不符。')
    elif any(name.count('::') != 1 or not name.partition('::')[0].strip() for name in scan.names):
        errors.append('主表存在非 Cadence 完整名，请先在转换页检查。')
    if scan.first_status not in ('verified', 'absent'):
        errors.append('首频点数据不完整或无法核验。')
    if errors:
        raise ValueError(' '.join([*errors, *scan.notes]))
    return scan


def build_clarity_block(sp_path, keywords, output_dir, log, hit='Port', miss='Open', case_sensitive=False):
    sp_filename = os.path.basename(sp_path)

    base_match = re.search(r'\.s(\d+)p$', sp_filename, re.IGNORECASE)
    if not base_match:
        log(f"[跳过] {sp_filename}: 不是标准 Touchstone (.s*p) 格式。", 'skip')
        return False

    base_name = re.sub(r'\.s\d+p$', '', sp_filename, flags=re.IGNORECASE)

    n = int(base_match.group(1))
    if not n:
        log(f'[跳过] {sp_filename}: 后缀端口数必须为正整数。', 'skip')
        return False
    scan = validated_scan(sp_path)
    ports = scan.names
    for message in scan.notes: log(message, 'info')
    if len(set(ports)) != n or any(',' in p for p in ports):
        log('完整名重复或含逗号，无法可靠指定裁剪端口。', 'skip'); return False

    script_actions = []  # 存放交替的 reduction 和 save 代码
    saved_paths = []; network_paths = []
    valid_reduction_count = 0

    source_expr = repr(os.path.abspath(sp_path))

    for group in keywords:
        kw = '_'.join(group)
        patterns = [re.compile('.*'.join(re.escape(part) for part in re.split(r'\*+', word)),
                               0 if case_sensitive else re.IGNORECASE) for word in group]
        matched_ports_count = 0
        port_status_list = []

        # 遍历文件真实端口匹配关键词
        for p in ports:
            if any(pattern.fullmatch(p) for pattern in patterns):
                port_status_list.append(f'{p} , {hit}')
                matched_ports_count += 1
            else:
                port_status_list.append(f'{p} , {miss}')

        if matched_ports_count == 0:
            log(f'[跳过] {kw}：未匹配端口。','skip'); continue
        log(f'{kw}：匹配 {matched_ports_count}/{n} 个端口。','info')
        retained = (matched_ports_count if hit == 'Port' else 0) + (n - matched_ports_count if miss == 'Port' else 0)
        if not retained:
            log(f'[跳过] {kw}：没有设为 Port 的端口。', 'skip')
            continue

        valid_reduction_count += 1

        # 1. 生成矩阵裁剪代码
        matrix_str = repr(port_status_list)
        reduction_code = f"network1.set_matrix_reduction({matrix_str})"

        # 2. 生成保存代码
        red_suffix = "_reduction" if valid_reduction_count == 1 else f"_reduction{valid_reduction_count}"

        # 安全过滤文件名非法字符
        kw_clean = re.sub(r'[\\/:*?"<>|]', '', kw.strip().strip('_'))
        new_ext = f".S{retained}P"

        save_filename = f"{base_name}{red_suffix}_saveas_{kw_clean}{new_ext}"
        network_name = f"{base_name}{red_suffix}{new_ext}"

        allowed = {Path(sp_path).parent.resolve(strict=True)}
        save_filepath = str(checked_target(Path(output_dir) / save_filename, allowed))
        network_filepath = str(checked_target(Path(output_dir) / network_name, allowed))

        save_dict_str = (
            f"{{'FileName' : {save_filepath!r}, "
            f"'Network' : {network_filepath!r}, "
            f"'MatrixType' : 'S', 'CurveFileType' : 'TouchStone', "
            f"'MatrixDataType' : 'RI', 'SaveInAFS' : False, "
            f"'PassivityEnforce' : False, 'MixedMode' : False, 'FreqUnit' : 'HZ'}}"
        )
        save_code = f"_portcut_before_save({save_filepath!r})\ncurvedb.save_curve({save_dict_str})"

        # 交替追加，确保先生效矩阵裁剪，再保存文件
        script_actions.append((f'Reduce {sp_filename} for {kw}',reduction_code))
        script_actions.append((f'Save {save_filename}',save_code))
        saved_paths.append(save_filepath); network_paths.append(network_filepath)

    if valid_reduction_count == 0:
        log(f"[跳过] {sp_filename}: 端口共 {len(ports)} 个，没有命中且保留 Port 的有效裁剪。", 'skip')
        return False

    # 拼接最终脚本
    script_content = [
        (f'Load {sp_filename}',f"curvedb.load_curve_files([{source_expr}])"),
        (f'Prepare network {sp_filename}', "viewMgr = curvedb.get_view_manager()\nviewMgr.update_view({'Source' : 'S', 'Method' : 'Amplitude', 'XLog' : False, 'YLog' : True})\n" + f"network1 = curvedb.find_network({source_expr})")
    ]
    # 插入交替绑定的动作
    script_content.extend(script_actions)

    for path in saved_paths:
        script_content.append((f'Close {Path(path).name}',f"curvedb.close_curve_files([{path!r}])"))
    script_content.append((f'Close {sp_filename}',f"curvedb.close_curve_files([{source_expr}])"))
    return script_content, saved_paths, network_paths


# ============================================================
# 主流程
# ============================================================
def run_main(win, sp_files, keywords, hit, miss):
    exe = Path(win.exe.get().strip().strip('"'))
    if not exe.is_absolute() or exe.suffix.lower() != '.exe' or not exe.is_file():
        win.set_status('请先选择有效的 Cadence EXE'); return
    case_sensitive = win.case_sensitive.get()
    visible = win.visible.get(); close = visible and win.auto_close.get()
    service = win.service
    if service.busy: return
    try: service.reserve(reads=sp_files)
    except (OSError, ValueError) as exc:
        win.set_status(str(exc)); return
    service.busy = True
    win.run_button.configure(state='disabled')
    win.set_status('正在读取 S 参数'); win.log(f'开始读取 {len(sp_files)} 个文件', 'step')
    def work(path):
        logs = []
        block = build_clarity_block(path, keywords, os.path.dirname(path),
                                    lambda *entry: logs.append(entry), hit, miss, case_sensitive)
        return logs, block
    def report(text):
        win.log(text, 'error' if '失败' in text else 'step')
    def finish(_):
        service.release(); service.busy = False
        if service.viewer: service.viewer.run_button.configure(state='normal')
    def ready(results):
        try: prepare(results)
        except Exception as exc:
            report(f'任务准备失败：{exc}'); finish(None)
    def prepare(results):
        claimed = {Path(p).resolve(): '本批输入' for p in sp_files}
        steps = [('Import Cadence modules','import curvedb\nimport os')]; cleanup = []
        for path, result in zip(sp_files, results):
            win.log(path, 'file')
            if isinstance(result, Exception):
                win.log(str(result), 'error'); continue
            logs, block = result
            for entry in logs: win.log(*entry)
            if block:
                commands, saved, networks = block
                sidecars = [str(Path(name).with_suffix('.ckt')) for name in saved]
                for target in [*saved, *networks, *sidecars]:
                    key = Path(target).resolve()
                    if key in claimed:
                        raise ValueError(f'路径冲突：{target}（{claimed[key]} 与 {path}）；整批未启动')
                    claimed[key] = path
                steps.extend(commands); cleanup.extend(sidecars)
                for output, sidecar in zip(saved, sidecars):
                    checked_target(sidecar, {Path(path).parent})
                    steps.append((f'Clean up {Path(sidecar).name}', cleanup_command(output, sidecar)))
        if not cleanup:
            report('没有有效裁剪，未启动 Cadence'); finish(None); return
        service.reserve(writes=[p for p in claimed if claimed[p] != '本批输入'])
        lines = []; total = len(steps)
        for index,(label,command) in enumerate(steps):
            text = f'Completed {index}/{total}. Next: {label}'
            lines.append(f'_portcut_progress({text!r})')
            lines.append(command)
        lines.append(f"_portcut_progress('Completed {total}/{total}')")
        if close:
            lines.append('try:\n    sigrity\nexcept NameError:\n    import sigrity')
            lines.append("_portcut_progress('Closing the Cadence GUI')")
        if close:
            lines.append('_portcut_closing()')
            lines.append('sigrity.exit(False)')
        service.run_cadence(service.root, str(exe), visible, '\n'.join(lines), report, finish)
    service.batch(service.root, sp_files, work, ready, win.set_status)


if __name__ == '__main__':
    run_app(AppRoot, LogWindow, APP_TITLE, validated_scan, checked_target)
