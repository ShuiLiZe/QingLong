# -*- coding: utf-8 -*-
"""Tekqart 每日打卡 业务逻辑回归测试（不联网）。"""
import contextlib
import importlib.util
import io
import os
import sys
import tempfile
from unittest.mock import patch

import requests

spec = importlib.util.spec_from_file_location('tekqart_daily', 'Tekqart每日打卡.py')
daily = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = daily
spec.loader.exec_module(daily)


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
    out.append(f'<a href="plugin.php?id=zqlj_sign&amp;sign=tok123" class="btna">{label}</a>')
    out.append('</body></html>')
    return ''.join(out)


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

# 2) check-only: reports pending, does not submit
s = Session()
code, out = run(s, ['--check'])
assert code == 0 and '今日待打卡' in out and s.sign_calls == 0

# 3) full run: one submit, readback confirms
s = Session()
code, out = run(s)
assert code == 0 and '打卡成功' in out and s.sign_calls == 1 and s.label == '今日已打卡'

# 4) already signed: no submit
s = Session(label='今日已打卡')
code, out = run(s)
assert code == 0 and out.strip() == '今日已打卡' and s.sign_calls == 0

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

print('All tekqart scenarios passed')
