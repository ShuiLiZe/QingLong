#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# cron: 15 8 * * *
# new Env('OpenOrigin 每日任务');
"""青龙依赖 requests，从环境变量 OPENORIGIN_COOKIE 读取本站登录 Cookie。
默认执行每日访问、签到和帖子访问，并从账户页复核在线时长和阅读奖励。
--check-only 只查询。本机可单独使用 --ego 模式。
"""
import argparse
import os
import re
import shutil
import secrets
import sys
from time import monotonic, sleep
from dataclasses import dataclass
from html.parser import HTMLParser

import requests

SITE = 'https://openorigin.link'
TIMEOUT = (8, 20)
NAMES = {'online': '在线', 'read': '阅读'}
UNITS = {'online': '分钟', 'read': '篇'}
TASK_PAGES = (('/account?view=wallet', ('online', 'read')),)
VOID_TAGS = set('area base br col embed hr img input link meta param source track wbr'.split())
PAIR = re.compile(r'(\d+)\s*/\s*(\d+)')
ONLINE_PAIR = re.compile(r'(\d+)(?:\s*分\s*\d+\s*秒)?\s*/\s*(\d+)')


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


def check_access(response, stage):
    status = response.status_code
    if status == 403:
        if response.headers.get('cf-mitigated', '').lower() == 'challenge':
            reason = 'Cloudflare 返回了访问验证页。'
        else:
            reason = '站点拒绝了本次请求，具体原因待确认。'
    elif status == 401:
        reason = '站点要求身份验证，请核对 OPENORIGIN_COOKIE 的登录状态。'
    elif response.is_redirect:
        reason = '站点返回了重定向，请核对站点入口和登录状态。'
    else:
        response.raise_for_status()
        return
    raise ValueError(f'{stage} 返回 HTTP {status}。{reason}')


def read_page(session, path):
    response = session.get(SITE + path, timeout=TIMEOUT, allow_redirects=False,
                           headers={'Cache-Control': 'no-cache'})
    check_access(response, f'读取页面 GET {path}')
    return SitePage(response.content.decode('utf-8', errors='replace'))


def homepage(session):
    page = read_page(session, '/')
    if not page.csrf or not (page.widget or page.visit):
        raise ValueError('本站首页未显示已登录的签到入口。')
    return page


def submit(session, page, action, **values):
    fields = {'_csrf': page.csrf, 'action': action, **values}
    response = session.post(SITE + '/actions/community', files={k: (None, v) for k, v in fields.items()},
                            headers={'Origin': SITE, 'Referer': SITE + '/'}, timeout=TIMEOUT, allow_redirects=False)
    check_access(response, f'POST /actions/community ({action})')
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


POLL_INTERVAL = 22
POLL_REFRESH = 45


def reading_targets(session, wanted):
    targets = []
    seen = set()
    for number in range(1, 101):
        if len(targets) >= wanted:
            break
        listing = read_page(session, f'/?view=list&url={number}')
        fresh = [path for path in listing.posts if path not in seen]
        if not fresh:
            break
        for path in fresh:
            seen.add(path)
            page = read_page(session, path)
            if not page.csrf:
                raise ValueError('帖子页面缺少会话标记，请检查登录状态。')
            if page.reading_id:
                targets.append(page.reading_id)
            if len(targets) >= wanted:
                break
    return targets


def poll_state(session, csrf, stream, seq, topic, reset, read_reset):
    fields = {'_csrf': csrf, 'action': 'poll_state', 'stream': stream,
              'seq': str(seq), 'topic_id': topic, 'reset': reset, 'read_reset': read_reset}
    response = session.post(SITE + '/actions/community',
                            files={name: (None, value) for name, value in fields.items()},
                            headers={'Origin': SITE, 'Referer': SITE + '/',
                                     'X-Requested-With': 'XMLHttpRequest', 'Accept': 'application/json'},
                            timeout=TIMEOUT, allow_redirects=False)
    check_access(response, 'POST /actions/community (poll_state)')
    result = response.json()
    if not isinstance(result, dict) or result.get('error'):
        raise ValueError('站点未确认在线计时。')
    return result


def collect_tasks(session, progress, deadline):
    csrf = homepage(session).csrf
    stream = secrets.token_hex(16)
    wanted = max(progress['read'].goal, 1)
    targets = reading_targets(session, wanted + 5)
    if progress['read'].count < progress['read'].goal and not targets:
        raise ValueError('公开列表中没有可浏览的帖子。')
    seq = 0
    position = 0
    previous = None
    refreshed = monotonic()
    while monotonic() < deadline:
        reading = progress['read'].count < progress['read'].goal and targets
        topic = targets[position % len(targets)] if reading else '0'
        read_reset = '1' if topic != previous else '0'
        poll_state(session, csrf, stream, seq, topic, '1' if seq == 0 else '0', read_reset)
        seq += 1
        previous = topic
        if monotonic() - refreshed >= POLL_REFRESH:
            before = progress
            progress = read_progress(session)
            report(progress, before)
            if reading and progress['read'].count > before['read'].count:
                position += 1
            refreshed = monotonic()
            if all(row.complete for row in progress.values()):
                break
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
    import json
    import subprocess
    import tempfile
    from pathlib import Path

    executable = shutil.which('ego-browser')
    if not executable:
        raise ValueError('本机未找到 ego-browser。青龙可用默认模式和本站 Cookie。')
    options = json.dumps({'minutes': wait_minutes, 'check': check_only})
    with tempfile.TemporaryDirectory(prefix='openorigin-') as folder:
        entry = Path(folder) / 'daily.mjs'
        entry.write_text('globalThis.openOriginOptions = ' + options + ';\n' + EGO_SCRIPT, encoding='utf-8')
        command = 'await import(' + json.dumps(entry.as_uri()) + ')'
        result = subprocess.run([executable, 'nodejs', '-e', command], check=False)
        if result.returncode:
            raise ValueError('EGO 运行中断，已入账的进度会在下次运行时重新核对。')


def main():
    parser = argparse.ArgumentParser(description='OpenOrigin 每日任务')
    parser.add_argument('--check-only', action='store_true', help='只读核查在线与阅读任务、奖励和签到')
    parser.add_argument('--ego', action='store_true', help='在本机复用 EGO 浏览器中的本站 GitHub 会话')
    parser.add_argument('--wait-minutes', type=int, default=110, help='浏览任务最长运行分钟数（默认 110）')
    args = parser.parse_args()
    if not 1 <= args.wait_minutes <= 240:
        parser.error('--wait-minutes 取值范围为 1 到 240。')
    if args.ego:
        run_ego(args.wait_minutes, args.check_only)
        return
    cookie = os.getenv('OPENORIGIN_COOKIE', '').strip()
    if not cookie or '\n' in cookie or '\r' in cookie or cookie.lower().startswith('cookie:'):
        raise ValueError('请设置 OPENORIGIN_COOKIE，填本站请求中的 Cookie 值。')
    with requests.Session() as session:
        for part in filter(None, map(str.strip, cookie.split(';'))):
            name, sep, value = part.partition('=')
            if not sep or not name:
                raise ValueError('OPENORIGIN_COOKIE 格式错误。')
            session.cookies.set(name, value, domain='openorigin.link', path='/', secure=True)
        if not session.cookies:
            raise ValueError('OPENORIGIN_COOKIE 没有可用的 Cookie。')
        if args.check_only:
            print('今日签到：' + ('已签到' if homepage(session).signed else '未签到'), flush=True)
            report(read_progress(session))
            return
        checkin(session)
        progress = read_progress(session)
        report(progress)
        if not all(row.complete for row in progress.values()):
            try:
                collect_tasks(session, progress, monotonic() + args.wait_minutes * 60)
            except ValueError as exc:
                print('计时中止：' + str(exc), flush=True)
        final = read_progress(session)
        report(final)
        pending = '、'.join(NAMES[k] for k, row in final.items() if not row.complete)
        if pending:
            print('未完成：' + pending + '；进度已按账户页核对。', flush=True)
        else:
            print('复核完成：在线与阅读任务及其奖励均已达标。', flush=True)


if __name__ == '__main__':
    try:
        main()
    except requests.RequestException as exc:
        status = exc.response.status_code if exc.response is not None else type(exc).__name__
        sys.exit(f'请求失败（{status}），请稍后重新运行。')
    except ValueError as exc:
        sys.exit(str(exc))
