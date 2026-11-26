"""Fixed entry point executed inside the Cadence Python interpreter."""
import hashlib
import hmac
import os
import socket
import struct



def receive(stream, count):
    data = bytearray()
    while len(data) < count:
        part = stream.recv(min(65536, count - len(data)))
        if not part:
            raise EOFError('Cadence connection closed')
        data.extend(part)
    return bytes(data)


def digest(key, data):
    return hmac.new(key, data, hashlib.sha256).digest()


def execute_job(namespace):
    port = int(os.environ.pop('PORTCUT_JOB_PORT'))
    key = bytes.fromhex(os.environ.pop('PORTCUT_JOB_KEY'))
    with socket.create_connection(('127.0.0.1', port), 30) as stream:
        nonce = os.urandom(32)
        stream.sendall(nonce + digest(key, b'client' + nonce))
        length = receive(stream, 8)
        tag = receive(stream, 32)
        if not hmac.compare_digest(tag, digest(key, b'size' + nonce + length)):
            raise ValueError('Invalid task sender')
        code = receive(stream, struct.unpack('!Q', length)[0])
        if not hmac.compare_digest(receive(stream, 32), digest(key, nonce + code)):
            raise ValueError('Invalid task signature')
        stream.sendall(b'R'); stream.settimeout(None)
        def completed():
            try:
                stream.sendall(b'D')
            except OSError:
                pass
        def message(kind, text):
            data = text.encode('utf-8', 'replace')[:32768]
            stream.sendall(kind + struct.pack('!I', len(data)) + data)
        namespace['_portcut_progress'] = lambda text: message(b'P', text)
        namespace['_portcut_closing'] = lambda: stream.sendall(b'X')
        try:
            exec(compile(code, '<Cadence port cut>', 'exec'), namespace)
            completed()
        except Exception as exc:
            message(b'E', type(exc).__name__ + (': ' + exc.strerror if isinstance(exc,OSError) and exc.strerror else ''))
            raise


if __name__ == '__main__' or 'PORTCUT_JOB_KEY' in os.environ and __name__ != 'cadence_bootstrap':
    execute_job(dict(globals()))
