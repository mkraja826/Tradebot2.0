"""Negotiate legacy MCP honestly when a host probes modern discovery.

The pinned v1 SDK cannot parse server/discover. Return its actual unsupported
method error immediately; never pretend to implement the modern protocol.
All other frames reach the signed MCP application byte for byte unchanged.
"""
import json
import os
import signal
import subprocess
import sys
import threading

CHILD = '--legacy-mcp-child'
MAX_FRAME = 1048576


def write_frame(stream, raw):
    remaining = memoryview(raw)
    while remaining:
        written = stream.write(remaining)
        if not isinstance(written, int) or written <= 0:
            raise OSError('MCP frame write failed')
        remaining = remaining[written:]
    stream.flush()


def discovery_error(raw):
    try:
        request = json.loads(raw)
    except (ValueError, UnicodeError):
        return None
    if (type(request) is not dict or request.get('jsonrpc') != '2.0'
            or request.get('method') != 'server/discover'
            or type(request.get('id')) not in (str, int)):
        return None
    return (json.dumps(dict(jsonrpc='2.0', id=request['id'],
                 error=dict(code=-32601, message='Method not found')),
                 separators=(',', ':')).encode() + b'\n')


def run(serve):
    if sys.argv[1:] == [CHILD]:
        return serve()
    if sys.argv[1:]:
        raise ValueError('unexpected connector arguments')
    # The release verifier already selected this root-owned signed archive.
    # No caller-selected command, interpreter, environment or identity is added.
    child = subprocess.Popen([sys.executable, '-I', os.path.abspath(sys.argv[0]), CHILD],
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=None, close_fds=True, bufsize=0)
    lock = threading.Lock()
    failed = threading.Event()

    def emit(raw):
        with lock:
            write_frame(sys.stdout.buffer, raw)

    def receive():
        try:
            while True:
                raw = sys.stdin.buffer.readline(MAX_FRAME + 1)
                if not raw:
                    break
                if len(raw) > MAX_FRAME:
                    failed.set()
                    break
                reply = discovery_error(raw)
                if reply is not None:
                    emit(reply)
                else:
                    write_frame(child.stdin, raw)
        except (OSError, ValueError):
            failed.set()
        finally:
            try:
                child.stdin.close()
            except OSError:
                pass

    def stop(number, frame):
        if child.poll() is None:
            child.terminate()
        raise SystemExit(128 + number)

    previous = {s: signal.signal(s, stop) for s in (signal.SIGTERM, signal.SIGINT)}
    reader = threading.Thread(target=receive, daemon=True)
    reader.start()
    try:
        while True:
            raw = child.stdout.readline(MAX_FRAME + 1)
            if not raw:
                break
            if len(raw) > MAX_FRAME:
                failed.set()
                break
            emit(raw)
        code = child.wait(timeout=10)
        if code or failed.is_set():
            raise SystemExit(code or 1)
    finally:
        for s, handler in previous.items():
            signal.signal(s, handler)
        if child.poll() is None:
            child.terminate()
            try:
                child.wait(timeout=5)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()
        child.stdout.close()
