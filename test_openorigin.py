import contextlib
import importlib.util
import io
import os
import sys
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('daily', 'O站每日任务.py')
daily = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = daily
spec.loader.exec_module(daily)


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

print('All scenarios passed')
