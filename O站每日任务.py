#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# cron: 15 8 * * *
# new Env('OpenOrigin 每日任务');
"""青龙依赖 requests / curl_cffi，从环境变量 OPENORIGIN_COOKIE 读取本站登录 Cookie。
默认执行每日访问、签到和帖子访问，并从账户页复核在线时长和阅读奖励。
--check-only 只查询。本机可单独使用 --ego 模式。

Cloudflare 说明
---------------
本站挂在 Cloudflare 后面。datacenter 出口（青龙 VPS）常被下发「管理型验证」
（HTTP 403 + 响应头 cf-mitigated: challenge）。纯 HTTP 缺两样东西：
  1) 浏览器的 TLS/JA3/JA4/HTTP2 指纹  -> 用 curl_cffi 的 impersonate 解决；
  2) 与该出口 IP 绑定、同 UA 的 cf_clearance 通行证 -> 需真实浏览器在「同一出口 IP」
     上解一次验证后取得。青龙里标准做法是 FlareSolverr（与脚本同一台 VPS，出口 IP 一致）。

因此本脚本：
  - 默认用 curl_cffi 伪装真实 Chrome 指纹请求；
  - 支持 OPENORIGIN_FLARESOLVERR=http://127.0.0.1:8191 自动获取/刷新 cf_clearance；
  - 把 cf_clearance + UA 缓存到 data/openorigin_cf.json，解一次复用多次；
  - 也可直接把浏览器里拿到的 cf_clearance 塞进 OPENORIGIN_COOKIE，并设 OPENORIGIN_UA；
  - --diagnose 打印每个端点的 HTTP 状态 / cf-ray / cf-mitigated，定位卡点。
"""
import argparse
import datetime
import html
import json
import os
import re
import secrets
import shutil
import sys
from html.parser import HTMLParser
from time import monotonic, sleep
from dataclasses import dataclass
from urllib.parse import urlencode, urlsplit

import requests

SITE = 'https://openorigin.link'
TIMEOUT = (8, 20)
NAMES = {'online': '在线', 'read': '阅读'}
UNITS = {'online': '分钟', 'read': '篇'}
TASK_PAGES = (('/account?view=wallet', ('online', 'read')),)
VOID_TAGS = set('area base br col embed hr img input link meta param source track wbr'.split())
PAIR = re.compile(r'(\d+)\s*/\s*(\d+)')
ONLINE_PAIR = re.compile(r'(\d+)(?:\s*分\s*\d+\s*秒)?\s*/\s*(\d+)')


def site_host():
    return urlsplit(SITE).hostname or 'openorigin.link'


# 默认伪装指纹；curl_cffi 版本不同支持集略有差异，构造失败会自动降级。
IMPERSONATE_DEFAULT = os.getenv('OPENORIGIN_IMPERSONATE') or 'chrome131'
IMPERSONATE_FALLBACKS = ('chrome131', 'chrome124', 'chrome120', None)
DEFAULT_UA = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
              '(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36')
CHALLENGE_MARKERS = ('just a moment', 'challenge-platform', 'cf_chl_opt', 'cf_chl_')


# --------------------------------------------------------------------------- #
# 传输层：curl_cffi 优先，requests 兜底
# --------------------------------------------------------------------------- #
def _curl_cffi():
    if os.getenv('OPENORIGIN_FORCE_REQUESTS'):
        return None
    try:
        from curl_cffi import requests as cffi  # type: ignore
        return cffi
    except Exception:
        return None


def _impersonation_candidates(preferred):
    seen = []
    for cand in (preferred, *IMPERSONATE_FALLBACKS):
        if cand not in seen:
            seen.append(cand)
    return seen


def make_session(impersonate=None):
    """构造底层会话。curl_cffi 可用则伪装浏览器指纹，否则退回 requests。"""
    preferred = impersonate or IMPERSONATE_DEFAULT
    cffi = _curl_cffi()
    if cffi is not None:
        for cand in _impersonation_candidates(preferred):
            try:
                session = cffi.Session(impersonate=cand) if cand else cffi.Session()
                try:
                    session.openorigin_impersonate = cand or 'default'
                    session.openorigin_transport = 'curl_cffi'
                except Exception:
                    pass
                return session
            except Exception:
                continue
    session = requests.Session()
    session.headers['User-Agent'] = DEFAULT_UA
    session.openorigin_transport = 'requests'
    return session


def transport_name():
    return 'curl_cffi' if _curl_cffi() is not None else 'requests'


def _set_cookie(session, name, value, domain=None, path='/'):
    domain = domain or site_host()
    secure = SITE.startswith('https://')
    try:
        session.cookies.set(name, value, domain=domain, path=path, secure=secure)
    except TypeError:
        try:
            session.cookies.set(name, value, domain=domain, path=path)
        except TypeError:
            session.cookies.set(name, value)


def parse_cookie(raw):
    pairs = []
    for part in filter(None, map(str.strip, raw.split(';'))):
        name, sep, value = part.partition('=')
        if not sep or not name:
            raise ValueError('OPENORIGIN_COOKIE 格式错误。')
        pairs.append((name.strip(), value))
    if not pairs:
        raise ValueError('OPENORIGIN_COOKIE 没有可用的 Cookie。')
    return pairs


def apply_cookies(session, pairs):
    for name, value in pairs:
        _set_cookie(session, name, value)


def form_kwargs(session, fields):
    """把表单字段转成当前传输层支持的 multipart 参数。

    requests 用 files={name:(None,value)}；curl_cffi 0.17+ 移除了 files，
    改用 CurlMime 对象走 multipart=（data= 会被忽略，需自己 addpart）。
    """
    transport = getattr(session, 'openorigin_transport', 'requests')
    pairs = {str(k): ('' if v is None else str(v)) for k, v in fields.items()}
    if transport == 'curl_cffi':
        try:
            from curl_cffi import CurlMime  # type: ignore
            mime = CurlMime()
            for k, v in pairs.items():
                mime.addpart(name=k, data=v.encode('utf-8'))
            return {'multipart': mime}
        except Exception:
            # 老版本 curl_cffi 或导入失败时退回 files 写法
            return {'files': {k: (None, v) for k, v in pairs.items()}}
    return {'files': {k: (None, v) for k, v in pairs.items()}}


# --------------------------------------------------------------------------- #
# Cloudflare 通行证：缓存 + FlareSolverr
# --------------------------------------------------------------------------- #
def flaresolverr_url():
    return os.getenv('OPENORIGIN_FLARESOLVERR', '').strip().rstrip('/')


def solver_headers():
    token = os.getenv('OPENORIGIN_SOLVER_TOKEN', '').strip()
    return {'X-Solver-Token': token} if token else {}


def cache_file():
    override = os.getenv('OPENORIGIN_CACHE', '').strip()
    if override:
        return override
    base = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(base, 'data', 'openorigin_cf.json')


def load_cache():
    try:
        with open(cache_file(), encoding='utf-8') as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def save_cache(data):
    path = cache_file()
    try:
        directory = os.path.dirname(path)
        if directory:
            os.makedirs(directory, exist_ok=True)
        with open(path, 'w', encoding='utf-8') as handle:
            json.dump(data, handle, ensure_ascii=False)
        os.chmod(path, 0o600)
    except Exception as exc:
        print('写入 CF 缓存失败：' + str(exc), flush=True)


def _pick_clearance(solution):
    for cookie in solution.get('cookies') or []:
        if cookie.get('name') == 'cf_clearance':
            return cookie.get('value', '')
    return ''


def _apply_solution(session, solution):
    for cookie in solution.get('cookies') or []:
        name = cookie.get('name')
        if not name:
            continue
        _set_cookie(session, name, cookie.get('value', ''),
                    domain=cookie.get('domain') or site_host(),
                    path=cookie.get('path') or '/')
    ua = solution.get('user_agent')
    if ua:
        try:
            session.headers['User-Agent'] = ua
        except Exception:
            pass


def solve_via_flaresolverr(target):
    base = flaresolverr_url()
    if not base:
        raise ValueError('未配置 OPENORIGIN_FLARESOLVERR，无法自动获取 cf_clearance。')
    payload = {'cmd': 'request.get', 'url': target, 'maxTimeout': 120000}
    response = requests.post(base + '/v1', json=payload, timeout=150, headers=solver_headers())
    response.raise_for_status()
    data = response.json()
    if data.get('status') != 'ok':
        raise ValueError('FlareSolverr 返回：' + str(data.get('message') or data.get('status')))
    solution = data.get('solution') or {}
    return {
        'cookies': solution.get('cookies') or [],
        'user_agent': solution.get('userAgent'),
        'saved_at': datetime.datetime.now().isoformat(timespec='seconds'),
    }


class SolverResponse:
    """把 flaresolverr-mini request.post 的 HTML 包装成 response 形状。"""

    def __init__(self, text):
        self.text = text or ''
        self.content = self.text.encode('utf-8', 'replace')
        self.status_code = 200

    def json(self):
        raw = self.text
        match = re.search(r'<pre[^>]*>(.*?)</pre>', raw, re.S | re.I)
        body = match.group(1) if match else raw
        start = body.find('{')
        end = body.rfind('}')
        if start < 0 or end < 0:
            raise ValueError('求解器响应中没有 JSON。')
        try:
            return json.loads(body[start:end + 1])
        except Exception:
            return json.loads(html.unescape(body[start:end + 1]))


def solver_post(session, target, fields):
    """让真实浏览器提交表单（Cloudflare 只放行浏览器会话）。成功返回 solution，未配置返回 None。"""
    base = flaresolverr_url()
    if not base or not isinstance(fields, dict):
        return None
    cookies = []
    try:
        jar = getattr(session.cookies, 'jar', None)
        if jar is not None:
            for cookie in jar:
                cookies.append({
                    'name': cookie.name,
                    'value': cookie.value,
                    'domain': cookie.domain or site_host(),
                    'path': cookie.path or '/',
                })
    except Exception:
        pass
    payload = {'cmd': 'request.post', 'url': target,
               'postData': urlencode(fields), 'maxTimeout': 120000,
               'cookies': cookies}
    response = requests.post(base + '/v1', json=payload, timeout=150, headers=solver_headers())
    response.raise_for_status()
    data = response.json()
    if data.get('status') != 'ok':
        raise ValueError('求解器返回：' + str(data.get('message') or data.get('status')))
    return data.get('solution') or {}


def _try_recover(session, target, exc):
    """请求遇到 Cloudflare 验证时尝试用 FlareSolverr 换一张通行证并重试。"""
    if not flaresolverr_url():
        return False
    try:
        solution = solve_via_flaresolverr(target)
        _apply_solution(session, solution)
        cache = load_cache() or {}
        cache.update({
            'cf_clearance': _pick_clearance(solution),
            'user_agent': solution.get('user_agent'),
            'saved_at': solution.get('saved_at'),
        })
        save_cache(cache)
        print('命中 Cloudflare 验证，已用 FlareSolverr 取得通行证，重试本次请求。', flush=True)
        return True
    except Exception as exc:
        print('FlareSolverr 处理失败：' + str(exc), flush=True)
        return False


def build_session(impersonate=None):
    """建立会话并注入缓存的 cf_clearance / UA。"""
    session = make_session(impersonate)
    cached = load_cache()
    if cached:
        clearance = cached.get('cf_clearance')
        if clearance:
            _set_cookie(session, 'cf_clearance', clearance)
        ua = cached.get('user_agent')
        if ua:
            try:
                session.headers['User-Agent'] = ua
            except Exception:
                pass
    ua_env = os.getenv('OPENORIGIN_UA', '').strip()
    if ua_env:
        try:
            session.headers['User-Agent'] = ua_env
        except Exception:
            pass
    return session


# --------------------------------------------------------------------------- #
# 页面解析与请求
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class Progress:
    count: int
    goal: int
    earned: int
    limit: int

    @property
    def complete(self):
        return self.count >= self.goal and self.earned >= self.limit


class SitePage(HTMLParser):
    def __init__(self, markup):
        super().__init__()
        self.csrf = self.operation = ''
        self.widget = self.visit = self.signed = False
        self.form = None
        self.stack = []
        self.tasks = {}
        self.posts = []
        self.reading_id = ''
        self.heartbeat = ''
        self.feed(markup)
        self.close()

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == 'meta' and a.get('name') == 'csrf-token':
            self.csrf = a.get('content', '')
        if tag == 'body' and a.get('data-auto-visit') == '1':
            self.visit = True
        if 'data-checkin-widget' in a:
            self.widget = True
            self.visit |= a.get('data-growth-visit') == '1'
            self.signed |= a.get('data-checkin-signed') == '1'
        if tag == 'a' and 'data-topic-link' in a:
            path = a.get('href') or ''
            path = path.removeprefix(SITE) if path.startswith(SITE + '/') else path
            if re.fullmatch(r'/msg\?id=[1-9][0-9]*', path):
                self.posts.append(path)
        if 'data-xp-reading' in a:
            self.reading_id = a.get('data-xp-reading') or ''
        if 'data-heartbeat' in a:
            self.heartbeat = a.get('data-heartbeat') or ''
        if tag == 'form':
            self.form = {}
        if tag == 'input' and self.form is not None:
            self.form[a.get('name')] = a.get('value', '')
        if tag not in VOID_TAGS:
            _, kind, field = self.stack[-1] if self.stack else ('', None, None)
            if 'data-xp-task' in a:
                kind, field = a['data-xp-task'], None
            if 'data-xp-counter' in a:
                field = 'counter'
            elif 'data-xp-earned' in a:
                field = 'earned'
            self.stack.append((tag, kind, field))

    def handle_data(self, data):
        if self.stack:
            _, kind, field = self.stack[-1]
            if kind in NAMES and field:
                fields = self.tasks.setdefault(kind, {})
                fields[field] = fields.get(field, '') + data

    def handle_endtag(self, tag):
        if tag == 'form' and self.form is not None:
            if self.form.get('action') == 'daily_checkin':
                self.operation = self.form.get('operation_id', '')
            self.form = None
        if tag not in VOID_TAGS:
            for index in range(len(self.stack) - 1, -1, -1):
                if self.stack[index][0] == tag:
                    del self.stack[index:]
                    break


class AccessChallenge(ValueError):
    pass


class CloudflareChallenge(AccessChallenge):
    def __init__(self, stage, status, ray=''):
        self.stage = stage
        self.status = status
        self.ray = ray
        extra = f'（cf-ray: {ray}）' if ray else ''
        hint = ''
        if flaresolverr_url():
            hint = ' 已尝试自动处理；若反复出现请确认 FlareSolverr 与脚本同出口 IP。'
        else:
            hint = (' 需配置 OPENORIGIN_FLARESOLVERR，或在浏览器中取得 cf_clearance 后'
                    '连同 OPENORIGIN_UA 一起填入 OPENORIGIN_COOKIE。')
        super().__init__(f'{stage} 返回 HTTP {status}。Cloudflare 返回了访问验证页{extra}。{hint}')


def _header(response, name):
    try:
        for key, value in response.headers.items():
            if key.lower() == name:
                return value
    except Exception:
        pass
    return response.headers.get(name, '') if hasattr(response, 'headers') else ''


def check_access(response, stage):
    status = response.status_code
    mitigated = str(_header(response, 'cf-mitigated')).lower() == 'challenge'
    interstitial = False
    if not mitigated and status in (403, 503):
        try:
            body = response.content.decode('utf-8', 'replace').lower()
        except Exception:
            body = ''
        interstitial = any(marker in body for marker in CHALLENGE_MARKERS)
    if mitigated or interstitial:
        raise CloudflareChallenge(stage, status, _header(response, 'cf-ray'))
    if status == 403:
        reason = '站点拒绝了本次请求，具体原因待确认。'
    elif status == 401:
        reason = '站点要求身份验证，请核对 OPENORIGIN_COOKIE 的登录状态。'
    elif 300 <= status < 400 or getattr(response, 'is_redirect', False):
        reason = '站点返回了重定向，请核对站点入口和登录状态。'
    else:
        response.raise_for_status()
        return
    raise ValueError(f'{stage} 返回 HTTP {status}。{reason}')


def _call(session, method, path, stage, form=None, **kwargs):
    target = SITE + path
    send = getattr(session, method)

    def do():
        payload = dict(kwargs)
        if form is not None:
            payload.update(form_kwargs(session, form))
        return send(target, **payload)

    response = do()
    try:
        check_access(response, stage)
    except CloudflareChallenge as exc:
        if form is not None:
            try:
                solution = solver_post(session, target, form)
            except Exception as err:
                print('求解器 POST 失败：' + str(err), flush=True)
                solution = None
            if solution:
                return SolverResponse(solution.get('response') or '')
        if _try_recover(session, target, exc):
            response = do()
            check_access(response, stage)
        else:
            raise
    return response


def read_page(session, path):
    response = _call(session, 'get', path, f'读取页面 GET {path}',
                     timeout=TIMEOUT, allow_redirects=False,
                     headers={'Cache-Control': 'no-cache'})
    return SitePage(response.content.decode('utf-8', errors='replace'))


def homepage(session):
    page = read_page(session, '/')
    if not page.csrf or not (page.widget or page.visit):
        raise ValueError('本站首页未显示已登录的签到入口。')
    return page


def submit(session, page, action, **values):
    fields = {'_csrf': page.csrf, 'action': action, **values}
    response = _call(session, 'post', '/actions/community',
                     f'POST /actions/community ({action})',
                     form=fields,
                     headers={'Origin': SITE, 'Referer': SITE + '/'},
                     timeout=TIMEOUT, allow_redirects=False)
    result = response.json()
    if not isinstance(result, dict) or result.get('error') or result.get('ok') is False:
        raise ValueError('站点未确认操作：' + action)
    return result


def checkin(session):
    page = homepage(session)
    if page.visit:
        visit = {}
        try:
            visit = submit(session, page, 'daily_visit')
        except AccessChallenge:
            raise
        except ValueError as exc:
            print(f'每日访问未确认：{exc}', flush=True)
        else:
            daily = visit.get('daily')
            if isinstance(daily, dict) and str(daily.get('login_xp')) == '1':
                print('每日访问：1 / 1 分', flush=True)
            else:
                print('每日访问：站点尚未确认积分。', flush=True)
        page = homepage(session)
        if visit.get('checked') in (True, 1, '1') and not page.signed:
            raise ValueError('访问回执与首页签到状态不一致。')
    if not page.signed:
        if not page.operation:
            raise ValueError('页面缺少签到操作编号。')
        submit(session, page, 'daily_checkin', operation_id=page.operation)
        if not homepage(session).signed:
            raise ValueError('已提交签到，首页尚未确认。')
    print('今日签到：已通过首页核实', flush=True)


def read_progress(session):
    result = {}
    for path, kinds in TASK_PAGES:
        page = read_page(session, path)
        for kind in kinds:
            record = page.tasks.get(kind, {})
            counter_pattern = ONLINE_PAIR if kind == 'online' else PAIR
            counter = counter_pattern.search(record.get('counter', ''))
            earned = PAIR.search(record.get('earned', ''))
            if not counter or not earned:
                raise ValueError('未能从账户页读取' + NAMES[kind] + '进度及奖励。')
            values = Progress(*map(int, counter.groups() + earned.groups()))
            if values.goal <= 0 or values.limit <= 0:
                raise ValueError(NAMES[kind] + '任务目标或奖励上限无法确认。')
            result[kind] = values
    return result


def report(progress, previous=None):
    for kind, label in NAMES.items():
        row = progress[kind]
        if previous is not None and previous.get(kind) == row:
            continue
        print(f'{label}：{row.count}/{row.goal} {UNITS[kind]}，已得 {row.earned}/{row.limit} O币', flush=True)


POLL_INTERVAL = 8
POLL_REFRESH = 24
READ_PROGRESS_TIMEOUT = 24


def reading_targets(session, deadline=None):
    seen = set()
    for number in range(1, 101):
        if deadline is not None and monotonic() >= deadline:
            return
        listing = read_page(session, f'/?view=list&url={number}')
        fresh = [path for path in dict.fromkeys(listing.posts) if path not in seen]
        if not fresh:
            break
        seen.update(fresh)
        for path in fresh:
            if deadline is not None and monotonic() >= deadline:
                return
            page = read_page(session, path)
            if not page.csrf:
                raise ValueError('帖子页面缺少会话标记，请检查登录状态。')
            if page.reading_id:
                yield page.reading_id, page.heartbeat, page.csrf


def poll_state(session, csrf, stream, seq, topic, reset, read_reset, hb_id='', seconds=''):
    fields = {'_csrf': csrf, 'action': 'poll_state', 'stream': stream,
              'seq': str(seq), 'topic_id': topic, 'reset': reset, 'read_reset': read_reset}
    referer = SITE + '/'
    if hb_id:
        fields['hb_id'] = hb_id
        fields['seconds'] = seconds or '30'
        referer = SITE + '/msg?id=' + hb_id
    response = _call(session, 'post', '/actions/community',
                     'POST /actions/community (poll_state)',
                     form=fields,
                     headers={'Origin': SITE, 'Referer': referer,
                              'X-Requested-With': 'XMLHttpRequest', 'Accept': 'application/json'},
                     timeout=TIMEOUT, allow_redirects=False)
    result = response.json()
    if not isinstance(result, dict):
        raise ValueError('站点未确认在线计时。')
    return result


def collect_tasks(session, progress, deadline):
    csrf = homepage(session).csrf
    stream = secrets.token_hex(16)
    targets = reading_targets(session, deadline)
    seq = 0
    topic = None
    heartbeat = ''
    last_hb = ''
    topic_csrf = csrf
    previous = None
    topic_started = refreshed = monotonic()
    started_at = monotonic()
    next_status = 0
    while monotonic() < deadline:
        read_done = progress['read'].count >= progress['read'].goal
        online_done = progress['online'].complete
        if read_done and online_done:
            break
        if not read_done and topic is None:
            try:
                topic, heartbeat, topic_csrf = next(targets)
            except StopIteration:
                topic, heartbeat, topic_csrf = '0', '', csrf
            topic_started = monotonic()
            if topic == '0':
                print('没有更多可用帖子，阅读任务以账户页为准。', flush=True)
        if heartbeat:
            last_hb = heartbeat
        hb = heartbeat or last_hb
        read_reset = '1' if topic != previous else '0'
        poll_state(session, topic_csrf, stream, seq, topic or '0',
                   '1' if seq == 0 else '0', read_reset, hb, '30')
        seq += 1
        previous = topic
        if monotonic() - refreshed >= POLL_REFRESH:
            before = progress
            progress = read_progress(session)
            report(progress, before)
            refreshed = monotonic()
            if all(row.complete for row in progress.values()):
                break
            if not read_done and topic not in (None, '0'):
                if progress['read'].count > before['read'].count:
                    topic = None
                    heartbeat = ''
                elif refreshed - topic_started >= READ_PROGRESS_TIMEOUT:
                    print('当前帖子在账户页没有带来阅读进度，换下一篇。', flush=True)
                    topic = None
                    heartbeat = ''
        elapsed = monotonic() - started_at
        if elapsed >= next_status:
            print('在线挂机：已 %d 秒（%02d:%02d），在线 %d/%d 分钟，阅读 %d/%d 篇' % (
                int(elapsed), int(elapsed) // 60, int(elapsed) % 60,
                progress['online'].count, progress['online'].goal,
                progress['read'].count, progress['read'].goal), flush=True)
            next_status = elapsed + 30
        wait_left = deadline - monotonic()
        if wait_left <= 0:
            break
        sleep(min(POLL_INTERVAL, wait_left))


EGO_SCRIPT = r'''
const site = 'https://openorigin.link';
const name = 'OpenOrigin daily';
const options = globalThis.openOriginOptions || {minutes:90,check:false};
const spaces = await listTaskSpaces();
const entry = spaces.find(s => s.name === name);
const task = !entry ? await createTaskSpace(name) : entry.ownership === 'user' ? await claimTaskSpace(name) : entry.ownership === 'agentDelegatedToUser' ? await takeOverTaskSpace(name) : await useTaskSpace(name);
const tabs = await task.tabs();
const saved = tabs.find(t => t.url.startsWith(site + '/'));
const page = saved ? task.page(saved.label) : await task.newPage();
const go = path => page.goto(site + path, {waitUntil:'domcontentloaded', timeout:20000});
const member = () => page.evaluate(() => !!document.querySelector('meta[name=xp-member]'));
if (!saved || !await member()) await go(options.check ? '/account' : '/');
if (!await member()) {
  await go('/login');
  await page.click('[data-github-form] button', {label:'使用 GitHub 登录'});
  await page.waitForFunction(() => location.hostname === 'github.com' || !!document.querySelector('meta[name=xp-member]'), undefined, {timeout:20000});
  if (new URL(await page.url()).hostname === 'github.com') {
    if (await page.evaluate(() => document.querySelectorAll('input[aria-label^="Continue as "]').length === 1)) {
      await page.click('input[aria-label^="Continue as "]', {label:'选择已登录的 GitHub 账号'});
    }
    try { await page.waitForFunction(() => location.hostname === 'openorigin.link' && !!document.querySelector('meta[name=xp-member]'), undefined, {timeout:20000}); }
    catch { await task.handOff(); throw Error('GitHub 需要手动选择账号或验证。完成后重新运行。'); }
  }
}
if (!await member()) throw Error('本站没有确认登录。');
async function ledger() {
  const report = await page.evaluate(async () => {
    const tasks = {};
    let signed = false, login = '', checkin = '';
    for (const url of ['/account','/account?view=wallet']) {
      const response = await fetch(url, {cache:'no-store', signal:AbortSignal.timeout(15000)});
      if (!response.ok || new URL(response.url).pathname !== '/account') throw Error('账号页读取失败');
      const doc = new DOMParser().parseFromString(await response.text(),'text/html');
      if (!doc.querySelector('meta[name=xp-member]')) throw Error('登录已失效');
      if (url === '/account') {
        signed = doc.querySelector('[data-checkin-widget]')?.dataset.checkinSigned === '1';
        login = doc.querySelector('[data-daily-login]')?.textContent.trim();
        checkin = doc.querySelector('[data-daily-checkin]')?.textContent.trim();
      }
      for (const n of doc.querySelectorAll('[data-xp-task=online], [data-xp-task=read]')) {
        const count = n.querySelector('[data-xp-counter]')?.textContent.trim();
        const earned = n.querySelector('[data-xp-earned]')?.textContent.trim();
        const pairs = [count,earned].map(t => t?.match(/(\d+)\s*\/\s*(\d+)/));
        if (pairs.some(p => !p || +p[2] <= 0)) throw Error('账号账本格式有变');
        tasks[n.dataset.xpTask] = {count,earned,done:pairs.every(p => +p[1] >= +p[2])};
      }
    }
    if (!['online','read'].every(k => tasks[k])) throw Error('账号账本缺少在线或阅读任务');
    return {signed,login,checkin,tasks:{online:tasks.online,read:tasks.read}};
  });
  console.log(JSON.stringify(report));
  return report;
}
let report = await ledger();
if (!options.check) {
  if (!report.signed) {
    await page.click('[data-checkin-widget] summary', {label:'展开每日签到'});
    await page.click('.o-checkin-form button[type=submit]', {label:'提交每日签到'});
    await page.waitForFunction(() => document.querySelector('[data-checkin-widget]')?.dataset.checkinSigned === '1',undefined,{timeout:15000});
    report = await ledger();
  }
  if (!report.signed) throw Error('签到尚未入账');
  const deadline = Date.now() + options.minutes * 60000;
  const seen = new Set();
  let queue = [], listPage = 0, stale = Date.now();
  while (!(report.tasks.online.done && report.tasks.read.done)) {
    if (Date.now() >= deadline) throw Error('达到运行时限，以上为实际账本');
    if (Date.now()-stale > 6*60000) throw Error('在线或阅读进度连续六分钟未增加');
    if (!queue.length) {
      if (++listPage > 100) throw Error('已用尽可浏览的帖子');
      await go('/?view=list&url=' + listPage);
      const paths = await page.evaluate(() => [...document.querySelectorAll('a[data-topic-link]')].filter(a => a.origin===location.origin && /^\/msg\?id=\d+$/.test(a.pathname+a.search)).map(a=>a.pathname+a.search));
      queue = [...new Set(paths)].filter(p => !seen.has(p));
      if (!paths.length) throw Error('列表没有帖子');
      if (!queue.length) continue;
    }
    const path = queue.shift(); seen.add(path);
    await go(path);
    if (!await member()) throw Error('本站登录已失效');
    const article = '[data-xp-reading]';
    if (!await page.evaluate(s=>!!document.querySelector(s),article)) continue;
    await page.cdp('Page.bringToFront');
    await page.evaluate(s=>document.querySelector(s).scrollIntoView({block:'start'}),article);
    for (const position of [0.15,0.45,0.75]) {
      if (Date.now() >= deadline) break;
      await page.evaluate(({s,position})=>{const box=document.querySelector(s).getBoundingClientRect(); window.scrollBy(0,box.top+Math.max(0,box.height-innerHeight)*position-60);},{s:article,position});
      await new Promise(resolve=>setTimeout(resolve,Math.min(18000, Math.max(0,deadline-Date.now()))));
    }
    const updated = await ledger();
    if (JSON.stringify(updated.tasks)!==JSON.stringify(report.tasks)) stale=Date.now();
    report=updated;
  }
}
if (!options.check) await task.finish({keep:[]});


'''


def run_ego(wait_minutes, check_only):
    import tempfile
    from pathlib import Path

    executable = shutil.which('ego-browser')
    if not executable:
        raise ValueError('本机未找到 ego-browser。青龙可用 curl_cffi / FlareSolverr 模式。')
    options = json.dumps({'minutes': wait_minutes, 'check': check_only})
    with tempfile.TemporaryDirectory(prefix='openorigin-') as folder:
        entry = Path(folder) / 'daily.mjs'
        entry.write_text('globalThis.openOriginOptions = ' + options + ';\n' + EGO_SCRIPT, encoding='utf-8')
        command = 'await import(' + json.dumps(entry.as_uri()) + ')'
        result = __import__('subprocess').run([executable, 'nodejs', '-e', command], check=False)
        if result.returncode:
            raise ValueError('EGO 运行中断，已入账的进度会在下次运行时重新核对。')


# --------------------------------------------------------------------------- #
# 诊断
# --------------------------------------------------------------------------- #
def diagnose():
    session = build_session()
    impersonate = getattr(session, 'openorigin_impersonate', '?')
    print(f'传输层：{transport_name()}；指纹：{impersonate}', flush=True)
    cached = load_cache()
    if cached and cached.get('cf_clearance'):
        print(f"CF 通行证缓存：有（保存于 {cached.get('saved_at', '?')}，UA={cached.get('user_agent', '?')}）", flush=True)
    else:
        print('CF 通行证缓存：无', flush=True)
    print('FlareSolverr：' + (flaresolverr_url() or '未配置'), flush=True)
    for path in ('/', '/account', '/account?view=wallet', '/login', '/?view=list&url=1'):
        try:
            response = session.get(SITE + path, timeout=TIMEOUT, allow_redirects=False)
            print(f"{path:24} HTTP {response.status_code}  "
                  f"cf-mitigated={_header(response, 'cf-mitigated') or '-'}  "
                  f"cf-ray={_header(response, 'cf-ray') or '-'}", flush=True)
        except Exception as exc:
            print(f'{path:24} 错误 {type(exc).__name__}: {exc}', flush=True)
    close = getattr(session, 'close', None)
    if close:
        try:
            close()
        except Exception:
            pass


def refresh_clearance():
    print('正在通过 FlareSolverr 解 Cloudflare 验证…', flush=True)
    solution = solve_via_flaresolverr(SITE + '/')
    if not _pick_clearance(solution):
        raise ValueError('FlareSolverr 未返回 cf_clearance；该站点可能无需通行证，或该端点未被拦截。')
    save_cache({
        'cf_clearance': _pick_clearance(solution),
        'user_agent': solution.get('user_agent'),
        'saved_at': solution.get('saved_at'),
    })
    print('已刷新 cf_clearance 并写入缓存：' + cache_file(), flush=True)


def main():
    started = monotonic()
    parser = argparse.ArgumentParser(description='OpenOrigin 每日任务')
    parser.add_argument('--check-only', action='store_true', help='只读核查在线与阅读任务、奖励和签到')
    parser.add_argument('--ego', action='store_true', help='在本机复用 EGO 浏览器中的本站 GitHub 会话')
    parser.add_argument('--wait-minutes', type=int, default=110, help='浏览任务最长运行分钟数（默认 110）')
    parser.add_argument('--diagnose', action='store_true', help='打印各端点 HTTP 状态与 Cloudflare 头，定位卡点')
    parser.add_argument('--refresh-cf', action='store_true', help='通过 FlareSolverr 刷新 cf_clearance 并写入缓存')
    args = parser.parse_args()
    if not 1 <= args.wait_minutes <= 240:
        parser.error('--wait-minutes 取值范围为 1 到 240。')
    lock_handle = None
    if not (args.diagnose or args.refresh_cf or args.ego or args.check_only):
        try:
            import fcntl
            import tempfile
            lock_path = os.getenv('OPENORIGIN_LOCK') or os.path.join(tempfile.gettempdir(), 'openorigin_daily.lock')
            lock_handle = open(lock_path, 'a+')
            fcntl.flock(lock_handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print('已有实例在运行，跳过本次。', flush=True)
            return 0
        except Exception:
            lock_handle = None
    if args.diagnose:
        diagnose()
        return
    if args.refresh_cf:
        refresh_clearance()
        return
    if args.ego:
        run_ego(args.wait_minutes, args.check_only)
        return
    cookie = os.getenv('OPENORIGIN_COOKIE', '').strip()
    if not cookie or '\n' in cookie or '\r' in cookie or cookie.lower().startswith('cookie:'):
        raise ValueError('请设置 OPENORIGIN_COOKIE，填本站请求中的 Cookie 值。')
    pairs = parse_cookie(cookie)
    session = build_session()
    apply_cookies(session, pairs)
    if not session.cookies:
        raise ValueError('OPENORIGIN_COOKIE 没有可用的 Cookie。')
    try:
        if args.check_only:
            print('今日签到：' + ('已签到' if homepage(session).signed else '未签到'), flush=True)
            report(read_progress(session))
            return
        progress = read_progress(session)
        report(progress)
        try:
            checkin(session)
        except AccessChallenge as exc:
            print('签到流程中止：' + str(exc), flush=True)
            return 1
        if not all(row.complete for row in progress.values()):
            try:
                collect_tasks(session, progress, monotonic() + args.wait_minutes * 60)
            except ValueError as exc:
                print('计时中止：' + str(exc), flush=True)
        final = read_progress(session)
        report(final)
        pending = '、'.join(NAMES[k] for k, row in final.items() if not row.complete)
        print('运行摘要：在线=%d/%d 阅读=%d/%d 耗时=%ds 结果=%s' % (
            final['online'].count, final['online'].goal,
            final['read'].count, final['read'].goal,
            int(monotonic() - started), '未完成' if pending else '达标'), flush=True)
        if pending:
            print('未完成：' + pending + '；进度已按账户页核对。', flush=True)
            return 1
        print('复核完成：在线与阅读任务及其奖励均已达标。', flush=True)
    finally:
        close = getattr(session, 'close', None)
        if close:
            try:
                close()
            except Exception:
                pass


if __name__ == '__main__':
    try:
        sys.exit(main())
    except requests.RequestException as exc:
        status = exc.response.status_code if exc.response is not None else type(exc).__name__
        sys.exit(f'请求失败（{status}），请稍后重新运行。')
    except ValueError as exc:
        sys.exit(str(exc))
