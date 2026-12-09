"""Cadence -py entry. Only the worker pinned in this file can be loaded."""
import hashlib
import hmac
import os
import socket
import struct


def receive(stream, n):
    data = bytearray()
    while len(data) < n:
        part = stream.recv(min(n - len(data), 65536))
        if not part:
            raise EOFError('Launcher disconnected')
        data.extend(part)
    return bytes(data)


def start(namespace):
    key = bytes.fromhex(os.environ.pop('PORTCUT_GO_KEY'))
    port = int(os.environ.pop('PORTCUT_GO_PORT'))
    with socket.create_connection(('127.0.0.1', port), 30) as conn:
        nonce = os.urandom(32)
        conn.sendall(nonce + hmac.digest(key, b'client' + nonce, 'sha256'))
        size, = struct.unpack('!I', receive(conn, 4))
        if not 0 < size <= 256 * 1024:
            raise ValueError('Invalid worker size')
        source = receive(conn, size)
        tag = receive(conn, 32)
        if (not hmac.compare_digest(tag, hmac.digest(key, b'worker' + nonce + source, 'sha256'))
                or hashlib.sha256(source).hexdigest() != '@WORKER_SHA256@'):
            raise ValueError('Unexpected worker')
        scope = {'__name__': '_portcut_worker'}
        exec(compile(source.decode('ascii'), '<portcut-worker>', 'exec'), scope)
        scope['main'](namespace, conn, key, nonce, receive)


if __name__ == '__main__' or 'PORTCUT_GO_KEY' in os.environ:
    start(globals())
