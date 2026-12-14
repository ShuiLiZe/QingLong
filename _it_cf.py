#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""集成验证：本机起一个会下发 Cloudflare 验证的假站 + 假 FlareSolverr，
用真实 curl_cffi 传输层跑一遍，证明「命中 cf-mitigated -> 取 cf_clearance -> 重试成功」链路。"""
import importlib.util
import os
import threading
import json
import tempfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

spec = importlib.util.spec_from_file_location('daily', 'O站每日任务.py')
daily = importlib.util.module_from_spec(spec)
spec.loader.exec_module(daily)

HOME = ('<meta name="csrf-token" content="tok">'
        '<body data-auto-visit="1">'
        '<div data-checkin-widget data-checkin-signed="1"></div>')


def is_clearance(handler):
    raw = handler.headers.get('Cookie', '')
    return 'cf_clearance=tok-123' in raw


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _challenge(self):
        self.send_response(403)
        self.send_header('cf-mitigated', 'challenge')
        self.send_header('cf-ray', 'test-ray-123')
        self.send_header('Content-Type', 'text/html')
        body = b'<html><title>Just a moment...</title><body>challenge-platform</body></html>'
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = urlsplit(self.path).path
        if path == '/flaresolverr/v1':
            return self.do_POST()
        if not is_clearance(self):
            return self._challenge()
        body = HOME.encode()
        self.send_response(200)
        self.send_header('Content-Type', 'text/html; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        length = int(self.headers.get('Content-Length', 0))
        raw = self.rfile.read(length)
        if urlsplit(self.path).path == '/flaresolverr/v1':
            payload = {
                'status': 'ok',
                'solution': {
                    'cookies': [{'name': 'cf_clearance', 'value': 'tok-123',
                                 'domain': '127.0.0.1', 'path': '/'}],
                    'userAgent': 'FakeSolverUA/1.0',
                },
            }
            body = json.dumps(payload).encode()
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        self._challenge()


def main():
    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f'http://127.0.0.1:{port}'
    cache = os.path.join(tempfile.gettempdir(), 'it_cf_cache.json')
    if os.path.exists(cache):
        os.remove(cache)
    os.environ['OPENORIGIN_CACHE'] = cache
    os.environ['OPENORIGIN_FLARESOLVERR'] = base + '/flaresolverr'
    daily.SITE = base
    try:
        session = daily.build_session()
        daily.apply_cookies(session, daily.parse_cookie('sid=abc'))
        # 第一次请求会命中 403 cf-mitigated；应自动走 FlareSolverr 取 cf_clearance 后重试成功。
        page = daily.homepage(session)
        assert page.csrf == 'tok' and page.widget and page.signed, 'homepage 解析失败'
        assert os.path.exists(cache), '未写入 CFD 缓存'
        saved = json.load(open(cache, encoding='utf-8'))
        assert saved.get('cf_clearance') == 'tok-123', saved
        # 缓存命中后第二次会话应直接带 cf_clearance，不再触发验证。
        session2 = daily.build_session()
        page2 = daily.homepage(session2)
        assert page2.signed, '缓存复用失败'
        print('INTEGRATION OK: challenge -> flaresolverr -> retry -> 200, cache reused')
    finally:
        server.shutdown()
        if os.path.exists(cache):
            os.remove(cache)


if __name__ == '__main__':
    main()
