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
        self.restricted = set()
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
        if 'data-restricted-topic' in a:
            ident = a.get('data-topic-id') or ''
            if re.fullmatch(r'[1-9][0-9]*', ident):
                self.restricted.add('/msg?id=' + ident)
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


class TopicRestricted(ValueError):
    """帖子存在，但当前账号等级不足，站点返回 403 锁定页。"""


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
    body = ''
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
        # 等级受限帖由站点返回 403 + 锁定页（无 cf-mitigated），不是 Cloudflare 拦截。
        if 'data-restricted-topic' in body or '用户等级未达标' in body:
            raise TopicRestricted(f'{stage} 返回 HTTP 403：帖子等级受限，当前账号等级不足。')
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
            if path in listing.restricted:
                print(f'跳过等级受限帖：{path}（列表标记）', flush=True)
                continue
            try:
                page = read_page(session, path)
            except TopicRestricted:
                print(f'跳过等级受限帖：{path}（HTTP 403 锁定页）', flush=True)
                continue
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
    parser.add_argument('--self-test', action='store_true', help='内置回归测试（原 test_openorigin.py）')
    parser.add_argument('--it-cf', action='store_true', help='内置集成验证（原 _it_cf.py）')
    parser.add_argument('--it-paste', action='store_true', help='内置集成验证（原 _it_paste.py）')
    parser.add_argument('--solver', action='store_true', help='启动内置 flaresolverr-mini（原 fs_mini.py）')
    args = parser.parse_args()
    if args.solver:
        _solver_main()
        return 0
    if args.self_test:
        return _self_test_openorigin()
    if args.it_cf:
        return _it_cf()
    if args.it_paste:
        return _it_paste()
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


# ===== 内置回归测试（原 test_openorigin.py）=====
def _self_test_openorigin():
    """内置回归测试（原 test_openorigin.py），不联网。"""
    import contextlib
    import io
    from unittest.mock import patch

    daily = sys.modules[__name__]
    class Response:
        def __init__(self, html='', payload=None):
            self.content = html.encode()
            self.payload = payload
            self.status_code = 200
            self.is_redirect = False

        def raise_for_status(self):
            pass

        def json(self):
            return self.payload


    class Session:
        def __init__(self, guest=False, online=12, read=4):
            self.cookies = daily.requests.cookies.RequestsCookieJar()
            self.guest = guest
            self.signed = False
            self.online = online
            self.read = read
            self.credited_topics = set()
            self.actions = []
            self.polls = []

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

        def get(self, url, **kwargs):
            assert kwargs['allow_redirects'] is False
            path = url.replace(daily.SITE, '')
            if self.guest:
                return Response('<html></html>')
            if path == '/':
                return Response('<meta name="csrf-token" content="tok"><body data-auto-visit="1">'
                                f'<div data-checkin-widget data-checkin-signed="{int(self.signed)}"></div>'
                                '<form><input name="action" value="daily_checkin">'
                                '<input name="operation_id" value="op-1"></form>')
            if path == '/account?view=wallet':
                return Response(f'<div data-xp-task="online"><e data-xp-counter>{self.online} / 60</e>'
                                '<e data-xp-earned>5 / 5</e></div>'
                                f'<div data-xp-task="read"><e data-xp-counter>{self.read} / 10</e>'
                                '<e data-xp-earned>5 / 5</e></div>')
            if path == '/?view=list&url=1':
                links = ''.join(f'<a data-topic-link href="/msg?id={n}">p{n}</a>' for n in range(11, 21))
                return Response(links)
            if path.startswith('/?view=list&url='):
                return Response('')
            if path.startswith('/msg?id='):
                ident = path.split('=')[1]
                return Response('<meta name="csrf-token" content="tok">'
                                f'<div data-xp-reading="{ident}">body</div>')
            raise AssertionError('unexpected GET ' + path)

        def post(self, url, files, **kwargs):
            assert url == daily.SITE + '/actions/community'
            fields = {k: v[1] for k, v in files.items()}
            if fields['action'] == 'poll_state':
                self.polls.append(fields)
                topic = fields['topic_id']
                if topic != '0' and topic not in self.credited_topics:
                    self.credited_topics.add(topic)
                    self.read = min(10, self.read + 1)
                self.online = min(60, self.online + 6)
                return Response(payload={'ok': True})
            action = fields['action']
            assert fields['_csrf'] == 'tok'
            self.actions.append(action)
            if action == 'daily_visit':
                return Response(payload={'daily': {'login_xp': 1}, 'checked': False})
            assert action == 'daily_checkin' and fields['operation_id'] == 'op-1'
            self.signed = True
            return Response(payload={'ok': True})


    def run(session, argv, interval=0):
        out = io.StringIO()
        env = {'OPENORIGIN_COOKIE': 'sid=abc; theme=dark'}
        elapsed = 0

        def advance(seconds):
            nonlocal elapsed
            elapsed += seconds

        with patch.dict(os.environ, env), patch.object(sys, 'argv', ['daily', *argv]), \
                patch.object(daily, 'build_session', return_value=session), \
                patch.object(daily, 'sleep', advance), patch.object(daily, 'monotonic', lambda: elapsed), \
                patch.object(daily, 'POLL_INTERVAL', interval), patch.object(daily, 'POLL_REFRESH', 0), \
                contextlib.redirect_stdout(out):
            session.exit_code = daily.main()
        return out.getvalue()


    # 1) full run: check-in + collect tasks
    s = Session(online=12, read=4)
    out = run(s, [])
    assert s.signed and s.actions == ['daily_visit', 'daily_checkin']
    assert s.online == 60 and s.read == 10, (s.online, s.read)
    first = s.polls[0]
    assert first['reset'] == '1' and first['read_reset'] == '1' and first['seq'] == '0'
    assert any(p['topic_id'] != '0' for p in s.polls)
    assert len({p['seq'] for p in s.polls}) == len(s.polls)
    assert '复核完成' in out

    # 2) already complete: no polling
    s = Session(online=60, read=10)
    out = run(s, [])
    assert not s.polls and s.actions == ['daily_visit', 'daily_checkin']

    # 3) check-only: no actions, no polls
    s = Session(online=20, read=2)
    out = run(s, ['--check-only'])
    assert not s.actions and not s.polls and '未签到' in out

    # 4) invalid session
    s = Session(guest=True)
    try:
        run(s, [])
    except ValueError:
        assert not s.actions
    else:
        raise AssertionError('guest accepted')

    # 5) A rejected daily visit does not prevent an independent check-in.
    challenge = Response()
    challenge.status_code = 403
    challenge.headers = {'cf-mitigated': 'challenge'}
    s = Session(online=60, read=10)
    normal_post = s.post


    def reject_visit(url, files, **kwargs):
        if files['action'][1] == 'daily_visit':
            s.actions.append('daily_visit')
            rejected = Response()
            rejected.status_code = 403
            rejected.headers = {}
            return rejected
        return normal_post(url, files, **kwargs)


    with patch.object(s, 'post', side_effect=reject_visit):
        out = run(s, [])
    assert s.signed and s.actions == ['daily_visit', 'daily_checkin']
    assert '每日访问未确认' in out and '今日签到：已通过首页核实' in out

    # 6) Read the wallet before writes. Stop at the first access challenge.
    for rejected_action, expected_actions in (
        ('daily_visit', ['daily_visit']),
        ('daily_checkin', ['daily_visit', 'daily_checkin']),
    ):
        s = Session(online=12, read=4)
        normal_post = s.post

        def reject_action(url, files, **kwargs):
            if files['action'][1] == rejected_action:
                return challenge
            return normal_post(url, files, **kwargs)

        with patch.object(s, 'post', side_effect=reject_action) as post:
            out = run(s, [])
        assert [call.kwargs['files']['action'][1] for call in post.call_args_list] == expected_actions
        assert out.index('在线：12/60') < out.index(rejected_action)
        assert '阅读：4/10' in out and 'Cloudflare' in out
        assert not s.signed and s.exit_code == 1

    # 7) The current wallet shows seconds in the online progress counter.
    wallet = Response('<div data-xp-task="online">'
                      '<e data-xp-counter>0 分 54 秒 / 60 分钟</e><e data-xp-earned>0 / 4 O币</e></div>'
                      '<div data-xp-task="read">'
                      '<e data-xp-counter>0 / 10 篇</e><e data-xp-earned>0 / 2 O币</e></div>')
    s = Session()
    with patch.object(s, 'get', return_value=wallet):
        progress = daily.read_progress(s)
    assert progress['online'] == daily.Progress(0, 60, 0, 4)
    assert progress['read'] == daily.Progress(0, 10, 0, 2)

    # 8) Resume from the wallet and advance if a previously counted post earns nothing.
    class ResumeSession(Session):
        def __init__(self):
            super().__init__(online=60, read=8)
            self.signed = True
            self.events = []

        def get(self, url, **kwargs):
            path = url.removeprefix(daily.SITE)
            if path == '/account?view=wallet':
                self.events.append(('wallet', self.read))
            elif path.startswith('/msg?id='):
                self.events.append(('open', path.split('=')[1]))
            return super().get(url, **kwargs)

        def post(self, url, files, **kwargs):
            if files['action'][1] == 'poll_state':
                topic = files['topic_id'][1]
                self.events.append(('poll', topic))
                if topic == '11':
                    return Response(payload={'ok': True})
            return super().post(url, files, **kwargs)


    s = ResumeSession()
    out = run(s, ['--wait-minutes', '8'], interval=22)
    assert s.read == 10, s.events[:10]
    assert s.events[:4] == [('wallet', 8), ('open', '11'), ('poll', '11'), ('wallet', 8)]
    assert s.events.index(('wallet', 9)) < s.events.index(('open', '13'))
    assert '复核完成' in out

    # 9) If reading is complete, the online task does not open any articles.
    s = ResumeSession()
    s.online = 54
    s.read = 10
    out = run(s, [])
    assert not any(event == 'open' for event, _ in s.events)
    assert [p['topic_id'] for p in s.polls] == ['0']
    assert '复核完成' in out

    # 10) A verification challenge stops at the first poll, preserves the wallet
    # result, and returns a nonzero exit status for the incomplete run.
    s = Session(online=12, read=4)
    s.signed = True
    normal_post = s.post


    def reject_poll(url, files, **kwargs):
        if files['action'][1] == 'poll_state':
            return challenge
        return normal_post(url, files, **kwargs)


    with patch.object(s, 'post', side_effect=reject_poll) as post:
        out = run(s, [])
    assert [call.kwargs['files']['action'][1] for call in post.call_args_list].count('poll_state') == 1
    assert '在线：12/60' in out and '阅读：4/10' in out
    assert 'Cloudflare' in out and '未完成' in out and '复核完成' not in out
    assert s.exit_code == 1

    # 11) solver token header: present only when the env var is set.
    os.environ['OPENORIGIN_SOLVER_TOKEN'] = 'tok123'
    try:
        assert daily.solver_headers() == {'X-Solver-Token': 'tok123'}
    finally:
        os.environ.pop('OPENORIGIN_SOLVER_TOKEN', None)
    assert daily.solver_headers() == {}

    # 12) reading_targets returns immediately when the deadline is already spent.
    with patch.object(daily, 'monotonic', lambda: 1000):
        assert list(daily.reading_targets(Session(), deadline=1000)) == []

    # 13) A topic flagged as restricted in the listing is never opened; reading moves on.
    class RestrictedListingSession(Session):
        def __init__(self, restricted=('11',)):
            super().__init__(online=60, read=8)
            self.restricted = {str(n) for n in restricted}
            self.opened = []

        def get(self, url, **kwargs):
            path = url.removeprefix(daily.SITE)
            if path.startswith('/?view=list&url='):
                if path.endswith('=1'):
                    links = ''.join(
                        ('<article data-topic-id="%s" data-restricted-topic>' % n if str(n) in self.restricted else '<article>')
                        + '<a data-topic-link href="/msg?id=%s">p%s</a></article>' % (n, n)
                        for n in range(11, 21))
                    return Response(links)
                return Response('')
            if path.startswith('/msg?id='):
                self.opened.append(path.split('=')[1])
            return super().get(url, **kwargs)


    s = RestrictedListingSession()
    out = run(s, [])
    assert s.read == 10 and s.online == 60 and not s.exit_code
    assert s.opened == ['12', '13'], s.opened
    assert '跳过等级受限帖：/msg?id=11（列表标记）' in out
    assert '计时中止' not in out and '复核完成' in out

    # 14) A 403 lock page for a topic that was not marked in the listing is skipped too.
    def locked_topic():
        page = Response('<html><body><section class="o-locked-content" data-restricted-topic>'
                        '<h2>用户等级未达标，无法查看</h2>'
                        '<p>此帖子需要 <strong>Lv2 及以上</strong>。你当前为 Lv1。</p>'
                        '</section></body></html>')
        page.status_code = 403
        page.headers = {'server-timing': 'cfOrigin;dur=205'}
        return page


    class LockedTopicSession(Session):
        def __init__(self):
            super().__init__(online=60, read=8)
            self.opened = []

        def get(self, url, **kwargs):
            path = url.removeprefix(daily.SITE)
            if path.startswith('/msg?id='):
                self.opened.append(path.split('=')[1])
                if path == '/msg?id=11':
                    return locked_topic()
            return super().get(url, **kwargs)


    s = LockedTopicSession()
    out = run(s, [])
    assert s.read == 10 and s.online == 60 and not s.exit_code
    assert s.opened == ['11', '12', '13'], s.opened
    assert '跳过等级受限帖：/msg?id=11（HTTP 403 锁定页）' in out
    assert '计时中止' not in out and '复核完成' in out

    # 15) A plain origin 403 without lock-page markers is still fatal.
    class ForbiddenSession(Session):
        def __init__(self):
            super().__init__(online=60, read=8)
            self.opened = []

        def get(self, url, **kwargs):
            path = url.removeprefix(daily.SITE)
            if path.startswith('/msg?id='):
                self.opened.append(path.split('=')[1])
                if path == '/msg?id=11':
                    page = Response('<html><body><h1>Forbidden</h1></body></html>')
                    page.status_code = 403
                    page.headers = {}
                    return page
            return super().get(url, **kwargs)


    s = ForbiddenSession()
    out = run(s, [])
    assert s.exit_code == 1 and s.read == 8
    assert s.opened == ['11'], s.opened
    assert '计时中止' in out and 'HTTP 403' in out
    assert '跳过等级受限帖' not in out and '复核完成' not in out

    # 16) A listing page containing only restricted topics does not stop pagination.
    class SparseListingSession(Session):
        def __init__(self):
            super().__init__(online=60, read=8)
            self.opened = []
            self.pages = []

        def get(self, url, **kwargs):
            path = url.removeprefix(daily.SITE)
            if path.startswith('/?view=list&url='):
                number = path.split('=')[-1]
                self.pages.append(number)
                if number == '1':
                    return Response('<article data-topic-id="11" data-restricted-topic>'
                                    '<a data-topic-link href="/msg?id=11">p11</a></article>'
                                    '<article data-topic-id="12" data-restricted-topic>'
                                    '<a data-topic-link href="/msg?id=12">p12</a></article>')
                if number == '2':
                    return Response(''.join(f'<a data-topic-link href="/msg?id={n}">p{n}</a>'
                                            for n in range(13, 16)))
                return Response('')
            if path.startswith('/msg?id='):
                self.opened.append(path.split('=')[1])
            return super().get(url, **kwargs)


    s = SparseListingSession()
    out = run(s, [])
    assert s.read == 10 and s.online == 60 and not s.exit_code
    assert s.pages[:2] == ['1', '2'], s.pages
    assert s.opened == ['13', '14'], s.opened
    assert '跳过等级受限帖：/msg?id=11（列表标记）' in out
    assert '跳过等级受限帖：/msg?id=12（列表标记）' in out
    assert '复核完成' in out

    print('All scenarios passed')
    return 0


# ===== 内置集成验证（原 _it_cf.py）=====
def _it_cf():
    """内置集成验证：Cloudflare challenge -> FlareSolverr -> retry -> cache reuse。"""
    import tempfile
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from urllib.parse import urlsplit

    daily = sys.modules[__name__]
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
    return 0


# ===== 内置集成验证（原 _it_paste.py）=====
def _it_paste():
    """内置集成验证：直接把 cf_clearance 放进 OPENORIGIN_COOKIE。"""
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from urllib.parse import urlsplit

    daily = sys.modules[__name__]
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
    return 0


# ===== 内置 flaresolverr-mini 求解器（原 fs_mini.py）=====
# 启动：python3 O站每日任务.py --solver（systemd ExecStart 指向这一条）
# 空闲 45 秒无请求自动关闭 Chromium（IDLE_TTL 可调，默认 45，<=0 禁用空闲回收）
_FS_MINI_B64 = """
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
"""


def _solver_main():
    """原 fs_mini.py：按需启动 Chromium、空闲 45 秒自动回收的 flaresolverr HTTP 服务。"""
    import base64 as _b64
    import zlib as _zlib
    _src = _zlib.decompress(_b64.b64decode(_FS_MINI_B64)).decode("utf-8")
    _ns = {"__name__": "__main__", "__file__": os.path.abspath(__file__)}
    exec(compile(_src, "fs_mini.py", "exec"), _ns)


if __name__ == '__main__':
    try:
        sys.exit(main())
    except requests.RequestException as exc:
        status = exc.response.status_code if exc.response is not None else type(exc).__name__
        sys.exit(f'请求失败（{status}），请稍后重新运行。')
    except ValueError as exc:
        sys.exit(str(exc))
