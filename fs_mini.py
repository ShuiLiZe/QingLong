#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
flaresolverr-mini —— 常驻浏览器版（selenium + 系统 chromium）。
与 FlareSolverr 兼容 request.get / request.post，但浏览器进程常驻复用，
单次请求不再冷启动、也不再等 cf_clearance（本站 Managed Challenge 只拦
curl_cffi/requests，真实 chromium 直接放行）。

环境变量：
  CHROME_BIN         chromium 可执行文件（默认 /usr/bin/chromium）
  CHROMEDRIVER_BIN   chromedriver 路径（默认 /usr/bin/chromedriver）
  PORT               监听端口（默认 8191）
  BIND               监听地址（默认 0.0.0.0；生产绑 192.168.32.1）
  SETTLE_MS          表单提交后等待页面稳定的毫秒（默认 1200）
  ALLOWED_HOSTS      允许的 URL 主机（逗号分隔，默认 openorigin.link,www.openorigin.link,tekqart.com,www.tekqart.com）
  SOLVER_TOKEN       非空时要求请求头 X-Solver-Token 相同
  MAX_HANDLE         单次 solve 最长持锁秒数，超时 os._exit 让 systemd 重启（默认 120）
"""
import json
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.chrome.service import Service

CHROME = os.getenv("CHROME_BIN", "/usr/bin/chromium")
DRIVER = os.getenv("CHROMEDRIVER_BIN", "/usr/bin/chromedriver")
PORT = int(os.getenv("PORT", "8191"))
BIND = os.getenv("BIND", "0.0.0.0")
SETTLE_MS = int(os.getenv("SETTLE_MS", "1200"))
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

AJAX_JS = r"""
const url = arguments[0], data = arguments[1];
const done = arguments[arguments.length - 1];
fetch(url, {
  method: 'POST',
  credentials: 'include',
  headers: {
    'Content-Type': 'application/x-www-form-urlencoded; charset=UTF-8',
    'X-Requested-With': 'XMLHttpRequest',
    'Accept': 'application/json'
  },
  body: String(data || '')
}).then(function (r) {
  return r.text().then(function (t) {
    done({status: r.status, ok: r.ok, text: t});
  });
}).catch(function (e) {
  done({status: 0, ok: false, text: String(e)});
});
"""

_LOCK = threading.Lock()
_DRIVER = None
_BUSY_AT = 0.0
ALLOWED_HOSTS = [h.strip().lower() for h in
                 os.getenv("ALLOWED_HOSTS", "openorigin.link,www.openorigin.link,tekqart.com,www.tekqart.com").split(",") if h.strip()]
SOLVER_TOKEN = os.getenv("SOLVER_TOKEN", "")
MAX_HANDLE = float(os.getenv("MAX_HANDLE", "120"))


def _url_ok(url):
    parts = urlsplit(url or "")
    host = (parts.hostname or "").lower()
    return parts.scheme == "https" and any(host == h or host.endswith("." + h) for h in ALLOWED_HOSTS)


def _watchdog():
    while True:
        time.sleep(2)
        if _BUSY_AT and time.time() - _BUSY_AT > MAX_HANDLE:
            print("flaresolverr-mini: solve 超过 %.0fs，退出待 systemd 重启" % MAX_HANDLE, flush=True)
            os._exit(2)


def _build_options():
    opts = Options()
    opts.binary_location = CHROME
    for arg in (
        "--headless=new",
        "--no-sandbox",
        "--disable-dev-shm-usage",
        "--disable-gpu",
        "--window-size=1280,900",
        "--disable-blink-features=AutomationControlled",
        "--no-first-run",
        "--no-default-browser-check",
        "--user-agent=" + UA,
    ):
        opts.add_argument(arg)
    opts.add_experimental_option("excludeSwitches", ["enable-automation"])
    opts.add_experimental_option("useAutomationExtension", False)
    return opts


def _driver():
    global _DRIVER
    if _DRIVER is None:
        drv = webdriver.Chrome(service=Service(DRIVER), options=_build_options())
        try:
            drv.execute_cdp_cmd(
                "Page.addScriptToEvaluateOnNewDocument",
                {"source": "Object.defineProperty(navigator,'webdriver',{get:()=>undefined})"},
            )
        except Exception:
            pass
        drv.set_page_load_timeout(40)
        _DRIVER = drv
    return _DRIVER


def _reset_driver():
    global _DRIVER
    try:
        if _DRIVER is not None:
            _DRIVER.quit()
    except Exception:
        pass
    _DRIVER = None


def _add_cookies(drv, cookies):
    for c in cookies or []:
        try:
            drv.add_cookie({
                "name": c.get("name", ""),
                "value": c.get("value", ""),
                "domain": c.get("domain") or ".openorigin.link",
                "path": c.get("path") or "/",
            })
        except Exception:
            pass


def _settle(drv, budget_ms):
    deadline = time.time() + max(0.4, budget_ms / 1000.0)
    while time.time() < deadline:
        try:
            if drv.execute_script("return document.readyState") == "complete":
                break
        except Exception:
            pass
        time.sleep(0.15)
    time.sleep(0.2)


def _solution(drv):
    try:
        ua = drv.execute_script("return navigator.userAgent")
    except Exception:
        ua = UA
    try:
        body = drv.page_source or ""
    except Exception:
        body = ""
    try:
        cookies = drv.get_cookies()
    except Exception:
        cookies = []
    try:
        url = drv.current_url
    except Exception:
        url = ""
    return {
        "status": "ok",
        "message": "",
        "solution": {
            "url": url,
            "status": 200,
            "cookies": cookies,
            "userAgent": ua,
            "response": body,
        },
    }


def _origin(url):
    parts = urlsplit(url)
    return "%s://%s" % (parts.scheme or "https", parts.netloc)


def solve_get(url):
    global _BUSY_AT
    if not _LOCK.acquire(timeout=10):
        return {"status": "error", "message": "solver busy"}
    _BUSY_AT = time.time()
    try:
        drv = _driver()
        try:
            drv.get(url)
        except Exception:
            pass
        _settle(drv, SETTLE_MS)
        return _solution(drv)
    finally:
        _BUSY_AT = 0.0
        _LOCK.release()


def solve_post(url, post_data, cookies):
    global _BUSY_AT
    if not _LOCK.acquire(timeout=10):
        return {"status": "error", "message": "solver busy"}
    _BUSY_AT = time.time()
    try:
        drv = _driver()
        try:
            drv.set_script_timeout(45)
            drv.delete_all_cookies()
            drv.get(_origin(url) + "/")
            _add_cookies(drv, cookies)
            result = drv.execute_async_script(AJAX_JS, url, post_data or "")
        except Exception:
            result = {"status": 0, "ok": False, "text": ""}
        _settle(drv, 300)
        try:
            solution = _solution(drv)["solution"]
        except Exception:
            _reset_driver()
            raise
        solution["status"] = int(result.get("status") or 200)
        solution["response"] = result.get("text") or ""
        return {"status": "ok", "message": "", "solution": solution}
    finally:
        _BUSY_AT = 0.0
        _LOCK.release()


class Handler(BaseHTTPRequestHandler):
    def _send(self, obj, code=200):
        payload = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self):
        self._send({"status": "ok", "message": "flaresolverr-mini", "version": "1.2"})

    def do_POST(self):
        if SOLVER_TOKEN and self.headers.get("X-Solver-Token", "") != SOLVER_TOKEN:
            self._send({"status": "error", "message": "unauthorized"}, 401)
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            req = json.loads(self.rfile.read(length) or b"{}")
        except Exception as exc:
            self._send({"status": "error", "message": "bad request: %s" % exc}, 400)
            return
        cmd = req.get("cmd")
        url = req.get("url")
        if not url:
            self._send({"status": "error", "message": "missing url"})
            return
        if not _url_ok(url):
            self._send({"status": "error", "message": "url not allowed"}, 400)
            return
        try:
            if cmd == "request.get":
                self._send(solve_get(url))
            elif cmd == "request.post":
                self._send(solve_post(url, req.get("postData") or "", req.get("cookies") or []))
            else:
                self._send({"status": "error", "message": "unsupported cmd: %s" % cmd})
        except Exception as exc:
            self._send({"status": "error", "message": "solve failed: %s" % exc})

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    server = ThreadingHTTPServer((BIND, PORT), Handler)
    threading.Thread(target=_watchdog, daemon=True).start()
    print("flaresolverr-mini (persistent) listening on %s:%d" % (BIND, PORT), flush=True)
    server.serve_forever()
