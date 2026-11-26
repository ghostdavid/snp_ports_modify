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

from cadence_bootstrap import digest, receive
from hmac import compare_digest


def bin_dirs():
    roots = [os.environ.get('SIGRITY_EDA_DIR'), r'C:\Cadence\Sigrity2026.1', r'D:\Cadence\Sigrity2026.1']
    return [Path(r.strip('"')) / 'tools' / 'bin' for r in roots if r]


def default_exe():
    return next((str(p) for d in bin_dirs() if (p := d / 'Clarity3DLayout.exe').is_file()), '')


def launch(exe, visible, source, report, accepted):
    entry = Path(__file__).resolve().with_name('cadence_bootstrap.py')
    if not entry.is_file():
        raise FileNotFoundError(entry)
    key = os.urandom(32)
    with socket.socket() as listener:
        listener.bind(('127.0.0.1', 0)); listener.listen(); listener.settimeout(1)
        env = dict(os.environ, PORTCUT_JOB_KEY=key.hex(), PORTCUT_JOB_PORT=str(listener.getsockname()[1]))
        process = subprocess.Popen([exe, *([] if visible else ['-NoUI']), '-py', str(entry)], env=env)
        report(f'已启动 Cadence（PID {process.pid}），等待接收任务')
        deadline = time.monotonic() + 120
        while time.monotonic() < deadline:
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
                data = source.encode('utf-8'); size = struct.pack('!Q', len(data))
                conn.settimeout(60)
                conn.sendall(size + digest(key, b'size' + nonce + size) + data + digest(key, nonce + data))
                if receive(conn, 1) != b'R': raise RuntimeError('任务接收失败')
                accepted(); report('Cadence 已接收代码，正在执行'); conn.settimeout(None)
                closing = False
                while True:
                    try:
                        status = receive(conn, 1)
                    except (EOFError, ConnectionResetError, TimeoutError):
                        if not closing: raise
                        status = b'D'
                    if status == b'X':
                        closing = True; conn.settimeout(30)
                        report('裁剪命令已执行，等待 Cadence 自动退出'); continue
                    if status == b'D' and closing:
                        try: result = process.wait(timeout=30)
                        except subprocess.TimeoutExpired:
                            raise RuntimeError('裁剪完成，但未确认 Cadence 自动退出') from None
                        if result: raise RuntimeError(f'裁剪完成，但 Cadence 异常退出（{result}）')
                        report('裁剪命令已执行，Cadence 进程已退出'); return
                    if status == b'D':
                        report('裁剪命令已执行，请核对结果文件'); return
                    if status not in (b'P', b'E'): raise RuntimeError('无法识别执行回报')
                    length, = struct.unpack('!I',receive(conn,4))
                    if length > 32768: raise RuntimeError('执行回报过长')
                    text = receive(conn,length).decode('utf-8','replace')
                    if status == b'E': raise RuntimeError(text)
                    report(text)
        raise TimeoutError('未收到 Cadence 连接，请核对程序、许可证及 -py 支持情况')


class ReadService:
    def __init__(self, root):
        self.root = root
        self.history = []; self.viewer = None
        self.busy = False
        self.limit = 8
        self.pool = ThreadPoolExecutor(max_workers=32)
        self.pending = deque(); self.active = {}; self.messages = SimpleQueue()
        self.tick()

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

    def run_cadence(self, owner, exe, visible, code, commands, report, finish):
        def run():
            def post(text): self.messages.put((self.root,report,text))
            def accepted(): self.messages.put((self.root,lambda s: self.record(s,'code'),commands))
            try: launch(exe, visible, code, post, accepted)
            except Exception as e: post(f'Cadence 运行失败：{e}')
            finally: self.messages.put((owner, finish, ''))
        threading.Thread(target=run, daemon=True).start()
