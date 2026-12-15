# -*- coding: utf-8 -*-
"""
new Env('Tekqart每日打卡');
cron: 35 8 * * *
青龙环境变量 TEKQART_COOKIE 填品技论坛登录 Cookie（含 auth、saltkey 等 Cookie）。
站点在 Cloudflare 后面：默认用 curl_cffi 伪装 Chrome 指纹，命中管理型验证时用 FlareSolverr
（同一出口 IP）取 cf_clearance 并缓存到 data/tekqart_cf.json。

  python3 Tekqart每日打卡.py            # 正常打卡
  python3 Tekqart每日打卡.py --check     # 只读，不提交
  python3 Tekqart每日打卡.py --diagnose  # 打印各端点 HTTP 状态 / cf-mitigated / cf-ray
  python3 Tekqart每日打卡.py --refresh-cf  # 通过 FlareSolverr 刷新 cf_clearance 写缓存
"""
import argparse
import datetime
import json
import os
import re
import sys
from html.parser import HTMLParser
from urllib.parse import parse_qs, urljoin, urlsplit

import requests

SITE = 'https://www.tekqart.com'
HOME = SITE + '/'
PAGE = HOME + 'plugin.php?id=zqlj_sign'
CREDIT_PAGE = HOME + 'home.php?mod=spacecp&ac=credit&showcredit=1'
TIMEOUT = (8, 20)
HOST = 'www.tekqart.com'

# 默认伪装指纹；curl_cffi 版本不同支持集略有差异，构造失败会自动降级。
IMPERSONATE_DEFAULT = os.getenv('TEKQART_IMPERSONATE') or 'chrome131'
IMPERSONATE_FALLBACKS = ('chrome131', 'chrome124', 'chrome120', None)
DEFAULT_UA = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
              '(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36')
CHALLENGE_MARKERS = ('just a moment', 'challenge-platform', 'cf_chl_opt', 'cf_chl_')


# --------------------------------------------------------------------------- #
# 传输层：curl_cffi 优先，requests 兜底
# --------------------------------------------------------------------------- #
def _curl_cffi():
    if os.getenv('TEKQART_FORCE_REQUESTS'):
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
                    session.tekqart_impersonate = cand or 'default'
                    session.tekqart_transport = 'curl_cffi'
                except Exception:
                    pass
                return session
            except Exception:
                continue
    session = requests.Session()
    session.headers['User-Agent'] = DEFAULT_UA
    session.tekqart_transport = 'requests'
    return session


def transport_name():
    return 'curl_cffi' if _curl_cffi() is not None else 'requests'


def _set_cookie(session, name, value, domain=None, path='/'):
    domain = domain or HOST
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
            raise ValueError('TEKQART_COOKIE 格式错误。')
        pairs.append((name.strip(), value))
    if not pairs:
        raise ValueError('TEKQART_COOKIE 没有可用的 Cookie。')
    return pairs


def apply_cookies(session, pairs):
    for name, value in pairs:
        _set_cookie(session, name, value)


# --------------------------------------------------------------------------- #
# Cloudflare 通行证：缓存 + FlareSolverr
# --------------------------------------------------------------------------- #
def flaresolverr_url():
    return os.getenv('TEKQART_FLARESOLVERR', '').strip().rstrip('/')


def solver_headers():
    token = os.getenv('TEKQART_SOLVER_TOKEN', '').strip()
    return {'X-Solver-Token': token} if token else {}


def cache_file():
    override = os.getenv('TEKQART_CACHE', '').strip()
    if override:
        return override
    base = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(base, 'data', 'tekqart_cf.json')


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
    """只采纳 Cloudflare 的通行证 Cookie；论坛的 XnMp_* Cookie 是另一套登录态，不覆盖。"""
    for cookie in solution.get('cookies') or []:
        name = cookie.get('name')
        if not name or name.startswith('XnMp_2132_'):
            continue
        _set_cookie(session, name, cookie.get('value', ''),
                    domain=cookie.get('domain') or HOST,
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
        raise ValueError('未配置 TEKQART_FLARESOLVERR，无法自动获取 cf_clearance。')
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
    except Exception as exc2:
        print('FlareSolverr 处理失败：' + str(exc2), flush=True)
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
    ua_env = os.getenv('TEKQART_UA', '').strip()
    if ua_env:
        try:
            session.headers['User-Agent'] = ua_env
        except Exception:
            pass
    return session


# --------------------------------------------------------------------------- #
# 页面解析与请求
# --------------------------------------------------------------------------- #
def onsite(url):
    p = urlsplit(url)
    return (p.scheme == 'https' and p.hostname in (HOST, 'tekqart.com') and
            p.port in (None, 443) and p.username is None and p.password is None)


class SignPage(HTMLParser):
    def __init__(self):
        super().__init__()
        self.logged = False
        self.actions = []
        self.href = None
        self.text = []

    def handle_starttag(self, tag, attrs):
        if tag == 'a':
            self.href = urljoin(PAGE, dict(attrs).get('href') or '')
            self.text = []

    def handle_data(self, data):
        if self.href:
            self.text.append(data)

    def handle_endtag(self, tag):
        if tag != 'a' or not self.href:
            return
        href, self.href = self.href, None
        if not onsite(href):
            return
        p = urlsplit(href)
        query = parse_qs(p.query)
        if p.path == '/member.php' and query.get('action') == ['logout']:
            self.logged = True
        if p.path == '/plugin.php' and query.get('id') == ['zqlj_sign'] and query.get('sign'):
            self.actions.append((''.join(self.text).strip(), href))


class AccessChallenge(ValueError):
    pass


class CloudflareChallenge(AccessChallenge):
    def __init__(self, stage, status, ray=''):
        self.stage = stage
        self.status = status
        self.ray = ray
        extra = f'（cf-ray: {ray}）' if ray else ''
        if flaresolverr_url():
            hint = ' 已尝试自动处理；若反复出现请确认 FlareSolverr 与脚本同出口 IP。'
        else:
            hint = (' 需配置 TEKQART_FLARESOLVERR，或在浏览器中取得 cf_clearance 后'
                    '连同 TEKQART_UA 一起填入 TEKQART_COOKIE。')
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
        reason = '站点要求身份验证，请核对 TEKQART_COOKIE 的登录状态。'
    elif 300 <= status < 400 or getattr(response, 'is_redirect', False):
        reason = '站点返回了重定向，请核对站点入口和登录状态。'
    else:
        response.raise_for_status()
        return
    raise ValueError(f'{stage} 返回 HTTP {status}。{reason}')


def _call(session, url, stage, recover=True, **kwargs):
    payload = {'timeout': TIMEOUT, 'allow_redirects': False,
               'headers': {'Cache-Control': 'no-cache', 'Referer': PAGE}}
    payload.update(kwargs)
    response = session.get(url, **payload)
    try:
        check_access(response, stage)
    except CloudflareChallenge as exc:
        if recover and _try_recover(session, url, exc):
            response = session.get(url, **payload)
            check_access(response, stage)
        else:
            raise
    return response


def account_page(session):
    html = _call(session, PAGE, '读取打卡页 GET /plugin.php?id=zqlj_sign').content.decode('utf-8', 'replace')
    page = SignPage()
    page.feed(html)
    if not page.logged:
        raise RuntimeError('无法确认账号登录，请检查论坛 Cookie。')
    if len(page.actions) != 1:
        raise RuntimeError('没有识别到唯一的账号打卡按钮。')
    return page, html


def account_button(session):
    return account_page(session)[0].actions[0]


_CHECKIN_FIELDS = ('最近打卡', '本月打卡', '连续打卡', '累计打卡', '累计奖励',
                   '最近奖励', '当前打卡等级')


def _checkin_block(html):
    match = re.search(r'<strong>\s*我的打卡动态\s*</strong>(.*?)</ul>', html, re.S)
    return match.group(1) if match else ''


def _page_field(html, label):
    match = re.search(re.escape(label) + r'\s*[:：]\s*([^<]+)', html)
    return ' '.join(match.group(1).split()) if match else ''


def parse_checkin_stats(html):
    """解析「我的打卡动态」块；只取本账号的数字。"""
    block = _checkin_block(html)
    if not block:
        return {}
    stats = {}
    for label in _CHECKIN_FIELDS:
        value = _page_field(block, label)
        if value:
            stats[label] = value
    match = re.search(r'id="extcreditmenu"[^>]*>\s*积分\s*[:：]\s*([\d,]+)', html)
    if match:
        stats['积分'] = match.group(1).replace(',', '')
    return stats


def parse_credit_stats(html):
    """积分页的当前经验值等字段；经验值和总积分是两列。"""
    stats = {}
    for label in ('经验值', '贡献度', '论坛币', '积分'):
        match = re.search(r'<em>\s*' + re.escape(label) + r'\s*[:：]\s*</em>\s*([0-9,]+)', html)
        if match:
            stats[label] = match.group(1).replace(',', '')
    return stats


def read_credit_stats(session):
    response = _call(session, CREDIT_PAGE, '读取积分页 GET ' + CREDIT_PAGE)
    return parse_credit_stats(response.content.decode('utf-8', 'replace'))


def format_checkin_detail(stats):
    if not stats:
        return ''
    summary = []
    if stats.get('最近奖励') is not None:
        summary.append('本次获得：' + stats['最近奖励'])
    if stats.get('经验值') is not None:
        summary.append('当前经验：' + stats['经验值'] + ' 点')
    if stats.get('积分') is not None:
        summary.append('总积分：' + stats['积分'])
    history = []
    for label in ('最近打卡', '本月打卡', '连续打卡', '累计打卡', '累计奖励', '当前打卡等级'):
        if stats.get(label):
            history.append(label + '：' + stats[label])
    blocks = []
    if summary:
        blocks.append('\n'.join(summary))
    if history:
        blocks.append('\n'.join(history))
    return '\n\n'.join(blocks)


def with_checkin_detail(base, session, html):
    stats = parse_checkin_stats(html)
    try:
        stats.update(read_credit_stats(session))
    except (ValueError, OSError, requests.RequestException) as exc:
        print('读取积分页失败：' + str(exc), file=sys.stderr)
    detail = format_checkin_detail(stats)
    return base + ('\n' + detail if detail else '')


def run(check_only):
    cookie = os.getenv('TEKQART_COOKIE', '').strip()
    if not cookie or '\r' in cookie or '\n' in cookie:
        raise RuntimeError('请在青龙环境变量 TEKQART_COOKIE 中填写单行论坛 Cookie。')
    pairs = parse_cookie(cookie)
    session = build_session()
    apply_cookies(session, pairs)

    page, page_html = account_page(session)
    label, action = page.actions[0]
    if label == '今日已打卡':
        return with_checkin_detail(label, session, page_html)
    if label != '点击打卡':
        raise RuntimeError('账号按钮状态未知。')
    if not onsite(action):
        raise RuntimeError('打卡链接不在站点域名内。')
    if check_only:
        return '账号已登录，今日待打卡。'
    challenge = None
    try:
        # 打卡是带 sign 的一次性 GET：不经过 Cloudflare 恢复重试，避免重放成功请求。
        _call(session, action, '提交打卡 GET ' + action, recover=False)
    except CloudflareChallenge as exc:
        challenge = exc
    except (OSError, requests.RequestException):
        print('提交连接中断，将只读回查账号状态。', file=sys.stderr)
    try:
        confirmed_page, confirmed_html = account_page(session)
        confirmed = confirmed_page.actions[0][0] == '今日已打卡'
    except (RuntimeError, OSError, requests.RequestException) as exc:
        raise RuntimeError(f'提交结果待确认，回查失败：{exc}') from None
    if confirmed:
        return with_checkin_detail('打卡成功，账号按钮已显示“今日已打卡”。', session, confirmed_html)
    if challenge is not None:
        raise challenge
    raise RuntimeError('已提交一次，网站未确认今日打卡。')


# --------------------------------------------------------------------------- #
# 诊断
# --------------------------------------------------------------------------- #
def diagnose():
    session = build_session()
    impersonate = getattr(session, 'tekqart_impersonate', '?')
    print(f'传输层：{transport_name()}；指纹：{impersonate}', flush=True)
    cached = load_cache()
    if cached and cached.get('cf_clearance'):
        print(f"CF 通行证缓存：有（保存于 {cached.get('saved_at', '?')}，UA={cached.get('user_agent', '?')}）", flush=True)
    else:
        print('CF 通行证缓存：无', flush=True)
    print('FlareSolverr：' + (flaresolverr_url() or '未配置'), flush=True)
    for path in ('/', '/plugin.php?id=zqlj_sign', '/member.php?mod=logging&action=login'):
        try:
            response = session.get(SITE + path, timeout=TIMEOUT, allow_redirects=False,
                                   headers={'Cache-Control': 'no-cache'})
            print(f"{path:38} HTTP {response.status_code}  "
                  f"cf-mitigated={_header(response, 'cf-mitigated') or '-'}  "
                  f"cf-ray={_header(response, 'cf-ray') or '-'}", flush=True)
        except Exception as exc:
            print(f'{path:38} 错误 {type(exc).__name__}: {exc}', flush=True)
    close = getattr(session, 'close', None)
    if close:
        try:
            close()
        except Exception:
            pass


def refresh_clearance():
    print('正在通过 FlareSolverr 解 Cloudflare 验证…', flush=True)
    solution = solve_via_flaresolverr(PAGE)
    if not _pick_clearance(solution):
        raise ValueError('FlareSolverr 未返回 cf_clearance；该站点可能无需通行证，或该端点未被拦截。')
    save_cache({
        'cf_clearance': _pick_clearance(solution),
        'user_agent': solution.get('user_agent'),
        'saved_at': solution.get('saved_at'),
    })
    print('已刷新 cf_clearance 并写入缓存：' + cache_file(), flush=True)


def main():
    parser = argparse.ArgumentParser(description='Tekqart 每日打卡')
    parser.add_argument('--check', action='store_true', help='只读，不提交')
    parser.add_argument('--diagnose', action='store_true', help='打印各端点 HTTP 状态与 Cloudflare 头，定位卡点')
    parser.add_argument('--refresh-cf', action='store_true', help='通过 FlareSolverr 刷新 cf_clearance 并写入缓存')
    parser.add_argument('--self-test', action='store_true', help='内置回归测试（原 test_tekqart.py）')
    args = parser.parse_args()
    if args.self_test:
        return _self_test_tekqart()
    if args.diagnose:
        diagnose()
        return 0
    if args.refresh_cf:
        refresh_clearance()
        return 0
    try:
        print(run(args.check), flush=True)
    except AccessChallenge as exc:
        print('Cloudflare 验证未通过：' + str(exc), flush=True)
        return 1
    except (RuntimeError, ValueError) as exc:
        print('运行失败：' + str(exc), flush=True)
        return 1
    return 0


# ===== 内置回归测试（原 test_tekqart.py）=====
def _self_test_tekqart():
    """内置回归测试（原 test_tekqart.py），不联网。"""
    import contextlib
    import io
    import tempfile
    from unittest.mock import patch

    daily = sys.modules[__name__]
    class Response:
        def __init__(self, text='', status=200, headers=None):
            self.content = text.encode('utf-8')
            self.text = text
            self.status_code = status
            self.headers = headers or {}
            self.is_redirect = False

        def raise_for_status(self):
            if self.status_code >= 400:
                raise requests.HTTPError(str(self.status_code))


    def html(label='点击打卡', logged=True):
        out = ['<html><body>']
        if logged:
            out.append('<a href="member.php?mod=logging&action=logout&formhash=f">退出</a>')
        out.append('<a id="extcreditmenu" href="home.php?mod=spacecp&amp;ac=credit&amp;showcredit=1">积分: 2634</a>')
        out.append(f'<a href="plugin.php?id=zqlj_sign&amp;sign=tok123" class="btna">{label}</a>')
        out.append('<div class="bm"><div class="bm_h cl"><strong>我的打卡动态</strong></div>'
                   '<div class="bm_c"><ul class="xl xl1">'
                   '<li>最近打卡：2026-12-15 01:17:57</li>'
                   '<li>本月打卡：3天</li><li>连续打卡：2天</li><li>累计打卡：4天</li>'
                   '<li>累计奖励：60经验值</li>'
                   '<li>最近奖励：13经验值</li><li>当前打卡等级：初来乍到</li>'
                   '</ul></div></div></body></html>')
        return ''.join(out)


    def credit_html():
        return ('<ul class="creditl"><li class="xi1 cl"><em> 经验值: </em>2364 点</li>'
                '<li><em> 贡献度: </em>0 点</li><li><em> 论坛币: </em>0 元</li>'
                '<li><em>积分: </em>2634</li></ul>')


    class Session:
        def __init__(self, label='点击打卡', logged=True):
            self.cookies = requests.cookies.RequestsCookieJar()
            self.logged = logged
            self.label = label
            self.sign_calls = 0
            self.gets = []

        def get(self, url, **kwargs):
            assert kwargs.get('allow_redirects') is False
            self.gets.append(url)
            if url == daily.PAGE:
                return Response(html(self.label, self.logged))
            if url == daily.CREDIT_PAGE:
                return Response(credit_html())
            if 'sign=' in url:
                self.sign_calls += 1
                self.label = '今日已打卡'
                return Response('<div id="messagetext">恭喜您，打卡成功！</div>')
            raise AssertionError('unexpected GET ' + url)


    def run(session, argv=(), cookie='XnMp_2132_auth=abc; XnMp_2132_saltkey=def'):
        out = io.StringIO()
        env = {'TEKQART_COOKIE': cookie, 'TEKQART_CACHE': _tmp}
        with patch.dict(os.environ, env), patch.object(sys, 'argv', ['tekqart', *argv]), \
                patch.object(daily, 'build_session', return_value=session), \
                contextlib.redirect_stdout(out):
            code = daily.main()
        return code, out.getvalue()


    _tmp = os.path.join(tempfile.gettempdir(), 'tekqart_test_cf.json')

    # 1) parser: logged in, one action, href absolutised
    p = daily.SignPage()
    p.feed(html())
    assert p.logged and len(p.actions) == 1 and p.actions[0][0] == '点击打卡'
    assert p.actions[0][1] == 'https://www.tekqart.com/plugin.php?id=zqlj_sign&sign=tok123'
    stats = daily.parse_checkin_stats(html())
    assert stats['最近奖励'] == '13经验值' and stats['积分'] == '2634'
    assert stats['当前打卡等级'] == '初来乍到'
    assert daily.parse_credit_stats(credit_html())['经验值'] == '2364'
    assert daily.parse_credit_stats(credit_html())['积分'] == '2634'
    assert daily.parse_checkin_stats('<html></html>') == {}
    assert daily.parse_credit_stats('<html></html>') == {}

    # 2) check-only: reports pending, does not submit
    s = Session()
    code, out = run(s, ['--check'])
    assert code == 0 and '今日待打卡' in out and s.sign_calls == 0

    # 3) full run: one submit, readback confirms
    s = Session()
    code, out = run(s)
    assert code == 0 and '打卡成功' in out and s.sign_calls == 1 and s.label == '今日已打卡'
    assert '本次获得：13经验值' in out and '当前经验：2364 点' in out and '总积分：2634' in out
    lines = out.splitlines()
    assert '本次获得：13经验值' in lines and '当前经验：2364 点' in lines and '总积分：2634' in lines
    assert '；' not in out.split('\n', 1)[1]

    # 4) already signed: no submit
    s = Session(label='今日已打卡')
    code, out = run(s)
    assert code == 0 and out.strip().startswith('今日已打卡') and s.sign_calls == 0
    assert '本次获得：13经验值' in out and '当前经验：2364 点' in out

    # 5) guest page rejected before any submit
    s = Session(logged=False)
    code, out = run(s)
    assert code == 1 and '无法确认账号登录' in out and s.sign_calls == 0

    # 6) post-submit disconnect: one readback only, confirmed from the page
    s = Session()
    orig_get = s.get


    def get_disconnect(url, **kwargs):
        if 'sign=' in url:
            s.sign_calls += 1
            s.label = '今日已打卡'
            raise requests.ConnectionError('disconnected')
        return orig_get(url, **kwargs)


    s.get = get_disconnect
    err = io.StringIO()
    with contextlib.redirect_stderr(err):
        code, out = run(s)
    assert code == 0 and '提交连接中断' in err.getvalue() and s.sign_calls == 1
    assert '打卡成功' in out

    # 7) challenge header detected; CF ray left in message
    r = Response('', 403, {'cf-mitigated': 'challenge', 'cf-ray': 'abc-AMS'})
    try:
        daily.check_access(r, '读取打卡页')
    except daily.CloudflareChallenge as exc:
        assert exc.ray == 'abc-AMS' and 'Cloudflare' in str(exc)
    else:
        raise AssertionError('challenge not detected')

    # 8) interstitial body also detected without the header
    r = Response('<title>Just a moment...</title>', 403)
    try:
        daily.check_access(r, 'x')
    except daily.CloudflareChallenge:
        pass
    else:
        raise AssertionError('interstitial not detected')

    # 9) recovery: one challenge, solve -> cf_clearance applied, retry succeeds
    class Flaky(Session):
        def __init__(self):
            super().__init__()
            self.n = 0

        def get(self, url, **kwargs):
            self.n += 1
            if self.n == 1:
                return Response('', 403, {'cf-mitigated': 'challenge', 'cf-ray': 'r1'})
            return super().get(url, **kwargs)


    flaky = Flaky()
    solution = {'cookies': [{'name': 'cf_clearance', 'value': 'CLEAR', 'domain': '.tekqart.com', 'path': '/'},
                           {'name': 'XnMp_2132_auth', 'value': 'EVIL', 'domain': '.tekqart.com', 'path': '/'}],
                'user_agent': 'UA-X', 'saved_at': 'now'}
    os.environ['TEKQART_FLARESOLVERR'] = 'http://127.0.0.1:8191'
    try:
        with patch.object(daily, 'solve_via_flaresolverr', return_value=solution) as sv:
            code, out = run(flaky)
        assert code == 0 and sv.called
        assert flaky.cookies.get('cf_clearance') == 'CLEAR'
        assert flaky.cookies.get('XnMp_2132_auth') == 'abc'  # forum login cookie not overwritten
        assert flaky.gets.count(daily.PAGE) == 2
    finally:
        os.environ.pop('TEKQART_FLARESOLVERR', None)

    # 10) cookie parsing and bad input
    assert daily.parse_cookie('a=1; b=2') == [('a', '1'), ('b', '2')]
    try:
        daily.parse_cookie('noequals')
    except ValueError:
        pass
    else:
        raise AssertionError('bad cookie accepted')

    try:
        open(daily.cache_file()).close()
    except Exception:
        pass

    # 11) off-site sign link never becomes an action
    p2 = daily.SignPage()
    p2.feed('<a href="https://evil.example/x?sign=1">点击打卡</a>')
    assert not p2.actions
    p3 = daily.SignPage()
    p3.feed('<a href="http://www.tekqart.com/plugin.php?id=zqlj_sign&sign=1">点击打卡</a>')
    assert not p3.actions

    # 12) a 3xx is refused before it can leave the site (no redirects followed)
    r302 = Response('', 302, {'Location': 'https://evil.example/'})
    try:
        daily.check_access(r302, 'x')
    except ValueError as exc:
        assert '重定向' in str(exc) and not isinstance(exc, daily.CloudflareChallenge)
    else:
        raise AssertionError('redirect accepted')

    # 13) challenge on the sign submission: single attempt, no recover replay, readback only
    class ChallengeOnSubmit(Session):
        def get(self, url, **kwargs):
            self.gets.append(url)
            if url == daily.PAGE:
                return Response(html('点击打卡'))
            if 'sign=' in url:
                self.sign_calls += 1
                return Response('', 403, {'cf-mitigated': 'challenge', 'cf-ray': 'sub1'})
            raise AssertionError('unexpected GET ' + url)


    cs = ChallengeOnSubmit()
    code, out = run(cs)
    assert code == 1 and cs.sign_calls == 1 and 'Cloudflare' in out

    # 14) 积分页失败只降级经验信息，不影响已确认的打卡成功
    class CreditFail(Session):
        def get(self, url, **kwargs):
            if url == daily.CREDIT_PAGE:
                raise requests.Timeout('timeout')
            return super().get(url, **kwargs)


    err = io.StringIO()
    with contextlib.redirect_stderr(err):
        code, out = run(CreditFail())
    assert code == 0 and '打卡成功' in out and '本次获得：13经验值' in out
    assert '当前经验' not in out and '读取积分页失败' in err.getvalue()

    print('All tekqart scenarios passed')
    return 0


if __name__ == '__main__':
    sys.exit(main())
