"""Loopback HTTP transport for the existing desktop UI and WebBridge."""

from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import hmac
import json
from pathlib import Path
import secrets
import threading
from urllib.parse import urlsplit


# Explicitly expose application operations, never arbitrary Python attributes or
# native window controls (close_window would terminate the whole server).
METHODS = frozenset({
    'bootstrap', 'poll', 'save', 'set_language', 'select_target',
    'set_task_specific', 'clear_task_specific', 'set_overall_strategy',
    'set_task_point_strategy', 'save_plans', 'claim_gem', 'switch_monthly',
    'download_update', 'start_quest', 'stop_quest', 'set_stop_after',
})


class BrowserServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, bridge, port=8765, html=None):
        self.bridge = bridge
        self.token = secrets.token_urlsafe(32)
        self.api_lock = threading.RLock()
        self.events = deque(maxlen=2000)
        self.sequence = 0
        if html is None:
            html = Path(__file__).with_name('ui.html').read_text(encoding='utf-8')
        config = json.dumps({'token': self.token})
        self.html = html.replace('<head>', '<head><script>window.WVD_WEB_CONFIG = '
                                 + config + ';</script>', 1).encode('utf-8')
        super().__init__(('127.0.0.1', port), BrowserHandler)
        self.url = f'http://127.0.0.1:{self.server_port}'
        self.hosts = {f'127.0.0.1:{self.server_port}', f'localhost:{self.server_port}'}

    def poll_events(self, cursor):
        # Every tab has its own cursor. Polling in one tab must not consume
        # another tab's logs or task completion events.
        if type(cursor) is not int or cursor < 0 or cursor > self.sequence:
            raise ValueError('无效的事件游标，请刷新页面')
        self.drain_events()
        return {'events': [event for seq, event in self.events if seq > cursor],
                'cursor': self.sequence}

    def drain_events(self):
        for event in self.bridge.poll():
            self.sequence += 1
            self.events.append((self.sequence, event))

    def service_actions(self):
        # Keep history bounded even when all browser tabs are closed.
        with self.api_lock:
            self.drain_events()


class BrowserHandler(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        # Polling happens four times per second; avoid filling application logs.
        pass

    def reply(self, status, body, content_type='application/json; charset=utf-8'):
        if not isinstance(body, bytes):
            body = json.dumps(body, ensure_ascii=False).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('X-Frame-Options', 'DENY')
        self.send_header('Content-Security-Policy', "frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(body)

    def valid_host(self):
        # Loopback binding alone does not prevent DNS rebinding attacks.
        if self.headers.get('Host') not in self.server.hosts:
            self.reply(403, {'error': '仅允许通过本机地址访问'})
            return False
        return True

    def do_GET(self):
        if not self.valid_host():
            return
        path = urlsplit(self.path).path
        if path == '/':
            self.reply(200, self.server.html, 'text/html; charset=utf-8')
        elif path == '/favicon.ico':
            self.reply(204, b'')
        else:
            self.reply(404, {'error': '不存在的页面'})

    def do_POST(self):
        if not self.valid_host():
            return
        origin = self.headers.get('Origin')
        if origin and origin != 'http://' + self.headers['Host']:
            self.reply(403, {'error': '不允许跨来源请求'})
            return
        token = self.headers.get('X-WVD-Token', '')
        if not hmac.compare_digest(token.encode('utf-8'), self.server.token.encode('ascii')):
            self.reply(403, {'error': '无效的会话，请刷新页面'})
            return
        path = urlsplit(self.path).path
        method = path.removeprefix('/api/')
        if not path.startswith('/api/') or method not in METHODS:
            self.reply(404, {'error': '不存在的操作'})
            return
        if self.headers.get_content_type() != 'application/json':
            self.reply(415, {'error': '请求必须为 JSON'})
            return
        try:
            length = int(self.headers.get('Content-Length', '0'))
            if not 0 < length <= 1024 * 1024:
                self.reply(413, {'error': '请求大小无效'})
                return
            payload = json.loads(self.rfile.read(length))
            args = payload.get('args', [])
            if not isinstance(args, list):
                raise ValueError('args 必须为数组')
            with self.server.api_lock:
                if method == 'poll':
                    result = self.server.poll_events(*args)
                else:
                    result = getattr(self.server.bridge, method)(*args)
            self.reply(200, {'result': result})
        except (ValueError, TypeError, AttributeError) as exc:
            self.reply(400, {'error': str(exc)})
        except Exception:
            # Keep internal paths and tracebacks out of HTTP responses.
            import logging
            logging.exception('浏览器界面操作失败: %s', method)
            self.reply(500, {'error': '操作失败，请查看终端日志'})
