#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""验证：直接把 cf_clearance 塞进 OPENORIGIN_COOKIE（无 FlareSolverr）也能通过。"""
import importlib.util, os, json, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

spec = importlib.util.spec_from_file_location('daily', 'O站每日任务.py')
daily = importlib.util.module_from_spec(spec)
spec.loader.exec_module(daily)

HOME = ('<meta name="csrf-token" content="tok"><body data-auto-visit="1">'
        '<div data-checkin-widget data-checkin-signed="1"></div>')

class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        if 'cf_clearance=tok-123' in self.headers.get('Cookie', ''):
            b = HOME.encode(); self.send_response(200)
            self.send_header('Content-Type', 'text/html'); self.send_header('Content-Length', str(len(b)))
            self.end_headers(); self.wfile.write(b)
        else:
            b = b'<title>Just a moment...</title>'; self.send_response(403)
            self.send_header('cf-mitigated', 'challenge'); self.send_header('Content-Length', str(len(b)))
            self.end_headers(); self.wfile.write(b)

srv = ThreadingHTTPServer(('127.0.0.1', 0), H); port = srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()
daily.SITE = f'http://127.0.0.1:{port}'
os.environ.pop('OPENORIGIN_FLARESOLVERR', None)
os.environ['OPENORIGIN_CACHE'] = os.path.join(os.environ.get('TEMP', '.'), 'nonexist_cf.json')
try:
    if os.path.exists(os.environ['OPENORIGIN_CACHE']): os.remove(os.environ['OPENORIGIN_CACHE'])
    s = daily.build_session()
    daily.apply_cookies(s, daily.parse_cookie('sid=abc; cf_clearance=tok-123'))
    page = daily.homepage(s)
    assert page.signed and page.csrf == 'tok'
    print('PASTE OK: cf_clearance from OPENORIGIN_COOKIE accepted, no solver needed')
finally:
    srv.shutdown()
    if os.path.exists(os.environ['OPENORIGIN_CACHE']): os.remove(os.environ['OPENORIGIN_CACHE'])
