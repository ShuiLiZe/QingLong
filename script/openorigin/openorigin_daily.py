#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# cron: 15 8 * * *
# new Env('OpenOrigin 每日任务');
"""青龙 Alpine 依赖 requests、selenium 和配套的 chromium、chromedriver。
其他环境可以用 playwright 和 Chromium（python -m playwright install chromium）。
OPENORIGIN_COOKIE：GitHub 授权后 openorigin.link 首页请求的 Cookie 值。
本机有 EGO 时可用 --ego 直接复用 GitHub 登录，无需填写 Cookie。
默认签到并通过网页完成在线时长和浏览他人帖子任务，最后重新读取任务和奖励。
--check-only 只查询，--online 兼容旧命令，--wait-minutes 默认 110 分钟。青龙任务超时请留足时间。
OPENORIGIN_BROWSER_CHANNEL=chrome 可改用已安装的 Chrome。OPENORIGIN_READ_URL 可指定首篇文章。
"""
import argparse
import os
import re
import shutil
import sys
from collections import deque
from dataclasses import dataclass
from html.parser import HTMLParser
from importlib.util import find_spec
from time import monotonic
from urllib.parse import parse_qs, urljoin, urlsplit

import requests

SITE = 'https://openorigin.link'
TIMEOUT = (8, 20)
NAMES = {'online': '在线', 'read': '阅读'}
UNITS = {'online': '分钟', 'read': '篇'}
TASK_PAGES = (('/account?view=wallet', ('online', 'read')),) 
VOID_TAGS = set('area base br col embed hr img input link meta param source track wbr'.split())
PAIR = re.compile(r'(\d+)\s*/\s*(\d+)')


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
        self.articles = []
        self.list_pages = []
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
        if tag == 'form':
            self.form = {}
        if tag == 'input' and self.form is not None:
            self.form[a.get('name')] = a.get('value', '')
        if tag == 'a' and a.get('href'):
            if 'data-topic-link' in a:
                article = article_url(urljoin(SITE + '/', a['href']))
                if article:
                    self.articles.append(article)
            elif re.fullmatch(r'/?\?view=list&url=[1-9]\d*', a['href']):
                self.list_pages.append(int(parse_qs(urlsplit(a['href']).query)['url'][0]))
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


def article_url(url):
    u = urlsplit(url)
    ids = parse_qs(u.query).get('id', [])
    if ((u.scheme, u.netloc, u.path) == ('https', 'openorigin.link', '/msg')
            and len(ids) == 1 and re.fullmatch(r'[1-9][0-9]*', ids[0])):
        return SITE + '/msg?id=' + ids[0]
    return None


def read_page(session, path):
    response = session.get(SITE + path, timeout=TIMEOUT, allow_redirects=False,
                           headers={'Cache-Control': 'no-cache'})
    if response.is_redirect or response.status_code in (401, 403):
        raise ValueError('站点要求重新登录或拒绝访问，请检查本站会话。')
    response.raise_for_status()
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
    if response.is_redirect:
        raise ValueError('签到操作被重定向，请检查本站会话。')
    response.raise_for_status()
    result = response.json()
    if not isinstance(result, dict) or result.get('error') or result.get('ok') is False:
        raise ValueError('站点未确认操作：' + action)
    return result


def checkin(session):
    page = homepage(session)
    if page.visit:
        visit = submit(session, page, 'daily_visit')
        daily = visit.get('daily')
        if not isinstance(daily, dict) or str(daily.get('login_xp')) != '1':
            raise ValueError('站点尚未确认每日访问积分。')
        print('每日访问：1 / 1 分', flush=True)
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
            counter = PAIR.search(record.get('counter', ''))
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
        if previous is None or previous.get(kind) != row:
            currency = 'O币' if kind in ('online', 'read') else '分'
            print(f'{label}：{row.count}/{row.goal} {UNITS[kind]}，已得 {row.earned}/{row.limit} {currency}', flush=True)


def topics(session, preferred):
    seen = set()
    if preferred:
        seen.add(preferred)
        yield preferred
    number = 1
    for _ in range(100):
        path = '/?view=list' + (f'&url={number}' if number > 1 else '')
        listing = read_page(session, path)
        for url in listing.articles:
            if url not in seen:
                seen.add(url)
                yield url
        if number + 1 not in listing.list_pages:
            return
        number += 1


def browse(session, initial, preferred, deadline, open_article, scroll_article, wait):
    progress = initial
    articles = topics(session, preferred)
    visited = deque(maxlen=15)
    next_refresh = monotonic()
    next_article = 0
    body = None
    while monotonic() < deadline:
        now = monotonic()
        if now >= next_refresh:
            fresh = read_progress(session)
            report(fresh, progress)
            progress = fresh
            if all(row.complete for row in fresh.values()):
                return
            next_refresh = now + 45
        if now >= next_article:
            more_posts = progress['read'].count < progress['read'].goal
            # Once post-based tasks are satisfied, continue reading articles already visited.
            if more_posts or not visited:
                url = next(articles, None)
                if url is None:
                    raise ValueError('公开列表中的帖子已浏览完，剩余进度尚未达到目标。')
                visited.append(url)
            else:
                visited.rotate(-1)
                url = visited[0]
            body = open_article(url)
            if body is None:
                next_article = monotonic() + 8
                wait(1)
                continue
            next_article = monotonic() + 120
        if body is not None:
            scroll_article(body)
        wait(max(0.001, min(15, deadline - monotonic())))


def run_playwright(session, initial, preferred, wait_minutes, cookies, channel):
    try:
        from playwright.sync_api import Error, sync_playwright
    except ImportError:
        raise ValueError('请安装 Playwright 和 Chromium，或安装 Selenium 和配套的系统 Chromium。') from None
    try:
        with sync_playwright() as pw:
            try:
                browser = pw.chromium.launch(headless=True, **({'channel': channel} if channel else {}))
            except Error:
                if channel:
                    raise
                browser = pw.chromium.launch(channel='chrome', headless=True)
            try:
                context = browser.new_context(viewport={'width': 1200, 'height': 800})
                context.add_cookies([{'name': c.name, 'value': c.value, 'url': SITE + (c.path or '/'), 'secure': True}
                                     for c in cookies])
                page = context.new_page()

                def open_article(url):
                    page.goto(url, wait_until='domcontentloaded', timeout=30000)
                    if not page.locator('meta[name="xp-member"]').count():
                        raise ValueError('浏览器打开的页面缺少登录标记。')
                    article = page.locator('[data-xp-reading]').first
                    if not article.count():
                        return None
                    article.scroll_into_view_if_needed(timeout=8000)
                    page.bring_to_front()
                    return article

                def scroll_article(article):
                    box = article.bounding_box()
                    if box and box['y'] + box['height'] > 360:
                        page.mouse.wheel(0, 180)
                    elif box:
                        article.scroll_into_view_if_needed(timeout=8000)

                browse(session, initial, preferred, monotonic() + wait_minutes * 60,
                       open_article, scroll_article, lambda seconds: page.wait_for_timeout(seconds * 1000))
            finally:
                browser.close()
    except Error as exc:
        summary = str(exc).splitlines()[0][:320]
        raise ValueError('浏览器运行失败：' + summary) from None


def run_system_chromium(session, initial, preferred, wait_minutes, cookies, chromium, chromedriver):
    from time import sleep

    try:
        from selenium import webdriver
        from selenium.common.exceptions import WebDriverException
        from selenium.webdriver.chrome.service import Service
        from selenium.webdriver.common.action_chains import ActionChains
        from selenium.webdriver.common.by import By
    except ImportError:
        raise ValueError('检测到系统 Chromium 和 ChromeDriver，请安装 Selenium。') from None

    options = webdriver.ChromeOptions()
    options.binary_location = chromium
    options.page_load_strategy = 'eager'
    for flag in ('--headless', '--window-size=1200,800', '--disable-dev-shm-usage'):
        options.add_argument(flag)
    if hasattr(os, 'geteuid') and os.geteuid() == 0:
        options.add_argument('--no-sandbox')

    scroll_into_view = 'arguments[0].scrollIntoView({block:"center"})'
    try:
        with webdriver.Chrome(service=Service(chromedriver), options=options) as browser:
            browser.set_page_load_timeout(30)
            browser.get(SITE + '/')
            if not browser.current_url.startswith(SITE + '/'):
                raise ValueError('浏览器打开本站首页时跳转到了其他站点。')
            for cookie in cookies:
                browser.add_cookie({'name': cookie.name, 'value': cookie.value,
                                    'path': cookie.path or '/', 'secure': True})

            def open_article(url):
                browser.get(url)
                if not browser.find_elements(By.CSS_SELECTOR, 'meta[name="xp-member"]'):
                    raise ValueError('浏览器打开的页面缺少登录标记。')
                articles = browser.find_elements(By.CSS_SELECTOR, '[data-xp-reading]')
                if not articles:
                    return None
                browser.switch_to.window(browser.current_window_handle)
                browser.execute_script(scroll_into_view, articles[0])
                return articles[0]

            def scroll_article(article):
                bottom = browser.execute_script('return arguments[0].getBoundingClientRect().bottom', article)
                if bottom > 360:
                    ActionChains(browser).scroll_by_amount(0, 180).perform()
                else:
                    browser.execute_script(scroll_into_view, article)

            browse(session, initial, preferred, monotonic() + wait_minutes * 60,
                   open_article, scroll_article, sleep)
    except WebDriverException as exc:
        summary = (exc.msg or type(exc).__name__).splitlines()[0][:320]
        raise ValueError('浏览器运行失败：' + summary) from None


def run_browser_tasks(session, initial, preferred, wait_minutes):
    cookies = [cookie for cookie in session.cookies if cookie.domain.lstrip('.') == 'openorigin.link']
    channel = os.getenv('OPENORIGIN_BROWSER_CHANNEL', '').strip()
    chromium = shutil.which('chromium') or shutil.which('chromium-browser')
    chromedriver = shutil.which('chromedriver')
    if not channel and chromium and chromedriver and find_spec('selenium') is not None:
        run_system_chromium(session, initial, preferred, wait_minutes, cookies, chromium, chromedriver)
    else:
        run_playwright(session, initial, preferred, wait_minutes, cookies, channel)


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
    parser.add_argument('--online', action='store_true', help='兼容旧参数，默认执行在线等每日任务')
    parser.add_argument('--check-only', action='store_true', help='只读核查在线与阅读任务、奖励和签到')
    parser.add_argument('--ego', action='store_true', help='在本机复用 EGO 浏览器中的本站 GitHub 会话')
    parser.add_argument('--wait-minutes', type=int, default=110, help='浏览任务最长运行分钟数（默认 110）')
    args = parser.parse_args()
    if not 1 <= args.wait_minutes <= 240:
        parser.error('--wait-minutes 取值范围为 1 到 240。')
    if args.ego:
        run_ego(args.wait_minutes, args.check_only)
        return
    raw = os.getenv('OPENORIGIN_READ_URL', '').strip()
    preferred = article_url(raw) if raw else None
    if raw and not preferred:
        raise ValueError('OPENORIGIN_READ_URL 必须是本站 /msg?id=数字 的帖子地址。')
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
            run_browser_tasks(session, progress, preferred, args.wait_minutes)
        final = read_progress(session)
        signed = homepage(session).signed
        report(final)
        if not signed or not all(row.complete for row in final.values()):
            raise ValueError('重新读取账户后，仍有任务、奖励或签到未完成。')
        print('复核完成：签到、在线与阅读任务及其奖励均已达标。', flush=True)


if __name__ == '__main__':
    try:
        main()
    except requests.RequestException as exc:
        status = exc.response.status_code if exc.response is not None else type(exc).__name__
        sys.exit(f'请求失败（{status}），请稍后重新运行。')
    except ValueError as exc:
        sys.exit(str(exc))
