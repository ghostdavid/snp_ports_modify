import ast
import os
import socket
import struct
import subprocess
import time
import threading
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from queue import SimpleQueue

from cadence_bootstrap import digest, receive, writer_guard
from hmac import compare_digest


def cleanup_command(output, path):
    return (f'_portcut_require_update({str(output)!r})\ntry:\n    os.remove({str(path)!r})\nexcept FileNotFoundError:\n'
            f'    _portcut_progress({("Skipping missing file: " + str(path))!r})\nelse:\n'
            f'    _portcut_progress({("Deleted " + str(path))!r})')


def traced_commands(source):
    class Trace(ast.NodeTransformer):
        def visit_Call(self, node):
            name = ast.unparse(node.func)
            if name.split('.')[0] not in {'curvedb', 'network', 'network1', 'viewMgr', 'sigrity', 'os'}:
                return self.generic_visit(node)
            # The original call is evaluated exactly once inside Cadence.
            call = ast.parse('_portcut_call(label, lambda: None)', mode='eval').body
            call.args[0] = ast.Constant(name)
            call.args[1].body = node
            return ast.copy_location(call, node)
    return ast.unparse(ast.fix_missing_locations(Trace().visit(ast.parse(source))))


def bin_dirs():
    root = os.environ.get('SIGRITY_EDA_DIR', '').strip().strip('"')
    return [Path(root) / 'tools' / 'bin'] if root else []


def default_exe():
    return next((str(p) for d in bin_dirs() if (p := d / 'Clarity3DLayout.exe').is_file()), '')


def launch(exe, visible, source, report, stop, dispatched):
    entry = Path(__file__).resolve().with_name('cadence_bootstrap.py')
    if not entry.is_file():
        raise FileNotFoundError(entry)
    key = os.urandom(32)
    with socket.socket() as listener:
        listener.bind(('127.0.0.1', 0)); listener.listen(); listener.settimeout(1)
        env = dict(os.environ, PORTCUT_JOB_KEY=key.hex(), PORTCUT_JOB_PORT=str(listener.getsockname()[1]))
        process = subprocess.Popen([exe, *([] if visible else ['-NoUI']), '-py', entry.as_posix()], env=env)
        report(f'已启动 Cadence（PID {process.pid}），等待接收任务')
        deadline = time.monotonic() + 120
        while time.monotonic() < deadline:
            if stop.is_set(): return
            try:
                conn, _ = listener.accept()
            except TimeoutError:
                if process.poll() is not None:
                    raise RuntimeError(f'进程在连接前退出（{process.returncode}）')
                continue
            with conn:
                conn.settimeout(5)
                try:
                    nonce, proof = receive(conn, 32), receive(conn, 32)
                except (OSError, EOFError):
                    continue
                if not compare_digest(proof, digest(key, b'client' + nonce)):
                    continue
                data = source.encode('ascii', 'backslashreplace'); size = struct.pack('!Q', len(data))
                conn.settimeout(60)
                conn.sendall(size + digest(key, b'size' + nonce + size))
                if receive(conn, 1) != b'G': raise RuntimeError('Cadence 未确认写入保护')
                if stop.is_set(): return
                dispatched.set()
                conn.sendall(data + digest(key, nonce + data))
                if receive(conn, 1) != b'R': raise RuntimeError('任务接收失败')
                report('Cadence 已接收代码，正在执行'); conn.settimeout(None)
                closing = False
                while True:
                    try:
                        status = receive(conn, 1)
                    except (EOFError, ConnectionResetError, TimeoutError):
                        if not closing: raise
                        # A launcher exiting is not proof that the interpreter has stopped.
                        guard = writer_guard()
                        if guard is not None:
                            guard()
                            raise RuntimeError('未确认 Cadence 执行端已退出') from None
                        status = b'D'
                    if status == b'X':
                        closing = True; conn.settimeout(30)
                        report('任务指令已执行，等待 Cadence 自动退出'); continue
                    if status == b'D' and closing:
                        try: result = process.wait(timeout=30)
                        except subprocess.TimeoutExpired:
                            raise RuntimeError('任务完成，但未确认 Cadence 自动退出') from None
                        if result: raise RuntimeError(f'任务完成，但 Cadence 异常退出（{result}）')
                        report('任务指令已执行，Cadence 进程已退出'); return
                    if status == b'D':
                        report('任务指令已执行，请核对结果文件'); return
                    if status not in (b'P', b'E'): raise RuntimeError('无法识别执行回报')
                    length, = struct.unpack('!I',receive(conn,4))
                    if length > 32768: raise RuntimeError('执行回报过长')
                    text = receive(conn,length).decode('utf-8','replace')
                    if status == b'E': raise RuntimeError(text)
                    report(text)
        raise TimeoutError('未收到 Cadence 连接，请核对程序、许可证及 -py 支持情况')


class ReadService:
    def __init__(self, root, pool, claims):
        self.claims = claims
        self.root = root
        self.history = []; self.viewer = None
        self.busy = False
        self.cadence_stop = None
        self.limit = min(32, (os.process_cpu_count() or 1) + 4)
        self.pool = pool
        self.pending = deque(); self.active = {}; self.messages = SimpleQueue()
        self.tick()

    def reserve(self, reads=(), writes=()):
        keys = dict(self.claims.get(self, {}))
        for mode, paths in [('read', reads), ('write', writes)]:
            for path in map(Path, paths):
                identifiers = [path.resolve()]
                if path.exists():
                    st = path.stat(); identifiers.append((st.st_dev, st.st_ino))
                for key in identifiers:
                    for owner, held in self.claims.items():
                        if owner is not self and key in held and 'write' in (mode, held[key]):
                            raise ValueError(f'其他页面正在使用文件：{path}')
                    keys[key] = mode
        self.claims[self] = keys

    def release(self):
        self.claims.pop(self, None)

    def record(self,msg,level='info'):
        self.history.append((msg,level))
        if self.viewer and self.viewer.root.winfo_exists(): self.viewer.display(msg,level)

    def batch(self, owner, paths, work, complete, progress):
        results = [None] * len(paths); remaining = len(paths)
        def finished(index, result):
            nonlocal remaining
            results[index] = result; remaining -= 1
            progress(f'已读取 {len(paths)-remaining}/{len(paths)}')
            if not remaining: complete(results)
        for i, path in enumerate(paths):
            self.pending.append((owner, work, path, i, finished))

    def tick(self):
        while not self.messages.empty():
            owner, callback, text = self.messages.get()
            if owner.winfo_exists(): callback(text)
        for future in list(self.active):
            if future.done():
                owner, i, finished = self.active.pop(future)
                if owner.winfo_exists():
                    try: result = future.result()
                    except Exception as exc: result = exc
                    finished(i, result)
        while self.pending and len(self.active) < self.limit:
            owner, work, path, i, done = self.pending.popleft()
            if owner.winfo_exists(): self.active[self.pool.submit(work, path)] = owner, i, done
        self.root.after(50, self.tick)

    def run_cadence(self, owner, exe, visible, code, report, finish):
        stop = self.cadence_stop = threading.Event()
        dispatched = threading.Event()
        def done(_):
            self.cadence_stop = None
            finish('')
        def run():
            def post(text): self.messages.put((self.root,report,text))
            try: launch(exe, visible, traced_commands(code), post, stop, dispatched)
            except Exception as e:
                post(f'Cadence 运行失败：{e}')
                if dispatched.is_set():
                    post('未确认外部写入结束，保留路径占用；可关闭窗口停止等待。')
                    while not stop.is_set():
                        try: guard = writer_guard()
                        except OSError: pass
                        else:
                            if guard is None: break
                            guard()
                        stop.wait(1)
            if not stop.is_set(): self.messages.put((owner, done, ''))
        threading.Thread(target=run, daemon=True).start()
