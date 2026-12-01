# -*- coding: utf-8 -*-
"""
new Env('恩山论坛签到');
cron: 30 8 * * *

恩山论坛自动签到 v2.0.0

功能：
- 恩山无线论坛（www.right.com.cn）每日自动签到，多账号支持
- 显示论坛站内真实用户名（取不到时显示“账号N”，不显示任何备注名）
- 签到前后各读一次积分，显示当前积分与本次获得（恩山币 / 贡献 / 积分 按种类给）
- formhash 自动获取：论坛首页 → 积分页 → 移动端 profile 接口，均不经过被 WAF 拦截的签到页
- 区分 WAF 拦截（可重试）与 cookie 失效（不可重试），失败重试 3 次、间隔 60 秒
- 全部账号跑完汇总推送一次（青龙自带 notify.py）

背景（2026-12-01 实测）：
只有签到页 https://www.right.com.cn/forum/erling_qd-sign_in.html 被阿里云 ESA 拦截，
响应头 X-Tengine-Error: denied by http_security_level_rule，返回的是阿里云滑块验证页
（aliyunCaptcha-sliding-slider / WAF_NC），里面没有 oo=[...] 数组，旧的 oo 解码方案
在该页面完全失效、拿不到 formhash。现在 formhash 改从同站未被拦截的页面获取，
签到请求也不再访问该页面，Referer 用论坛首页。

更新说明:
### 2026.12.02 v2.0.0
- 🚀 改为单文件脚本，只依赖 requests，不再需要 config/token.json 与 notification.py
- 🔑 账号改走环境变量 enshanCookie（多账号用 & 或换行分隔），可选 enshanUA
- 📊 签到前后读取积分，显示当前积分与本次增量；昵称显示论坛真实用户名
- 🛡️ 判定真实结果：成功 / 今日已签到 / WAF 拦截（可重试）/ cookie 失效（不可重试）
- 📢 所有账号汇总后统一推送一次

配置说明:
1. 账号变量 (enshanCookie):
   值填整段浏览器 Cookie 字符串（含 rHEX_2132_auth、rHEX_2132_saltkey、acw_tc 等）
   多账号用 & 或换行分隔（Cookie 本身含 ; 和 =，不要用它们分隔）

2. UA 变量 (enshanUA，可选):
   自定义 User-Agent，不填则用默认桌面 Chrome UA

3. 推送设置 (青龙面板):
   - 自动调用青龙面板自带的 notify.py
   - 没有 notify.py 时只在控制台打印，不影响签到

依赖安装:
- requests

定时规则建议 (Cron):
30 8 * * *

From: ShuiLiZe
Update: 2026.12.02
"""

import json
import logging
import os
import re
import sys
import time
import warnings
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

import requests

# -------------------------- 青龙通知模块 --------------------------
try:
    from notify import send as ql_send
    print("✅ 已加载青龙通知模块：notify.py")
except ImportError:
    print("⚠️ 未发现 notify.py，仅在控制台输出日志（不影响运行）")
    ql_send = None

warnings.filterwarnings("ignore")

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(message)s',
    datefmt='%H:%M:%S',
)
logger = logging.getLogger('恩山论坛')

# -------------------------- 环境变量 --------------------------
ENV_COOKIE_NAME = 'enshanCookie'
ENV_UA_NAME = 'enshanUA'
DEFAULT_UA = (
    'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) '
    'AppleWebKit/537.36 (KHTML, like Gecko) '
    'Chrome/144.0.0.0 Safari/537.36'
)

# -------------------------- 重试配置 --------------------------
# 签到页被 WAF 拦截的根因已绕开，重试只用来兜网络抖动 / WAF 偶发。
MAX_ATTEMPTS = 3              # 总尝试次数（含第一次）
RETRY_INTERVAL_SECONDS = 60   # 两次尝试间隔 60 秒
# 只有这些归因值得重试；cookie 失效重试多少次都没用
RETRYABLE_REASONS = ('waf', 'network', 'http', 'unknown')
RETRYABLE_KEYWORDS = (
    '503', '502', '504', 'WAF', 'formhash',
    'Timeout', 'timed out', 'Connection', '连接',
)

BASE_URL = 'https://www.right.com.cn/forum'
INDEX_URL = f'{BASE_URL}/'
CREDIT_URL = f'{BASE_URL}/home.php?mod=spacecp&ac=credit'
PROFILE_API_URL = f'{BASE_URL}/api/mobile/index.php?version=4&module=profile'
SIGN_URL = f'{BASE_URL}/plugin.php?id=erling_qd:action&action=sign'

# 依次尝试的 formhash 来源：(说明, URL, 响应类型)
FORMHASH_SOURCES = (
    ('论坛首页', INDEX_URL, 'html'),
    ('积分页', CREDIT_URL, 'html'),
    ('移动端接口', PROFILE_API_URL, 'json'),
)

# 阿里云 ESA / WAF 拦截特征
WAF_MARKERS = (
    'aliyunCaptcha',
    'WAF_NC',
    'http_security_level_rule',
    'X-Tengine-Error',
)

# 未登录 / 游客特征（用于页面探测）
GUEST_MARKERS = (
    '抱歉，您尚未登录',
    '您尚未登录',
    '您需要登录后才可以',
    '您还不是会员',
    '请先登录',
    '登录后才能继续',
    'member.php?mod=logging&action=login',
)

# 判定签到响应时用的严格子集：页面里出现登录链接不足以证明 cookie 失效
GUEST_MARKERS_STRICT = GUEST_MARKERS[:-1]

# 签到成功 / 今日已签到特征
SUCCESS_MARKERS = (
    '签到成功',
    '签到获得',
    '已签到',
    '已经签到',
)

# formhash 提取：退出链接里的 formhash=xxx，以及表单里的 name="formhash" value="xxx"
FORMHASH_PATTERNS = (
    r'member\.php\?mod=logging(?:&amp;|&)action=logout(?:&amp;|&)formhash=([0-9a-zA-Z]{8})',
    r'name=["\']formhash["\'][^>]{0,40}?value=["\']([0-9a-zA-Z]{8})["\']',
    r'value=["\']([0-9a-zA-Z]{8})["\'][^>]{0,40}?name=["\']formhash["\']',
)


# 论坛真实用户名：Discuz 登录后首页右上角是 <strong class="vwmy"><a ...>用户名</a>
USERNAME_PATTERNS = (
    r'<strong[^>]*class="vwmy"[^>]*>\s*<a[^>]*>\s*([^<]{1,40}?)\s*</a>',
    r'class="vwmy"[^>]*>\s*([^<]{1,40}?)\s*<',
    r'<span[^>]*class="vwmy"[^>]*>\s*([^<]{1,40}?)\s*</span>',
)
# 这些显然不是用户名，命中了也不能用
USERNAME_BLACKLIST = ('登录', '注册', '立即注册', '游客', '匿名', '退出')


def _extract_username(text: str) -> Optional[str]:
    """从论坛 HTML 里抠登录用户名，取不到返回 None。"""
    if not text:
        return None
    for pattern in USERNAME_PATTERNS:
        match = re.search(pattern, text)
        if not match:
            continue
        name = re.sub(r'\s+', ' ', match.group(1)).strip()
        if not name or len(name) > 40:
            continue
        if any(word in name for word in USERNAME_BLACKLIST):
            continue
        return name
    return None


CREDIT_LIST_PATTERN = re.compile(
    r'<ul[^>]*class="[^"]*creditl[^"]*"[^>]*>(.*?)</ul>', re.S
)
CREDIT_ITEM_PATTERN = re.compile(
    r'<em>\s*([^<:：]{1,20}?)\s*[:：]\s*</em>\s*([\-0-9]+)'
)
# 派生项：由其他积分换算得出，不作为独立积分种类展示
CREDIT_DERIVED_NAMES = ('总积分',)


def _decode_text(response: requests.Response) -> str:
    """按内容真实编码解码（本站 Discuz 页面多为 GBK，接口返回 UTF-8）。"""
    raw = response.content or b''
    for encoding in ('utf-8', 'gb18030'):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode('utf-8', 'ignore')


def _format_credits(credits: Dict[str, int]) -> str:
    """{'恩山币': 32, '积分': 0} -> '恩山币 32、积分 0'"""
    return '、'.join(f'{name} {value}' for name, value in credits.items())


def _parse_cookie_string(cookies: str) -> Dict[str, str]:
    """把 Cookie 字符串拆成字典（同名取最后一个）。"""
    jar: Dict[str, str] = {}
    if not cookies:
        return jar
    for raw in cookies.split(';'):
        part = raw.strip()
        if not part or '=' not in part:
            continue
        key, value = part.split('=', 1)
        key = key.strip()
        if key:
            jar[key] = value.strip()
    return jar


def _looks_like_waf(text: str) -> bool:
    if not text:
        return False
    return any(marker in text for marker in WAF_MARKERS)


def _looks_like_guest(text: str) -> bool:
    if not text:
        return False
    return any(marker in text for marker in GUEST_MARKERS)


def _find_key(data: Any, keys: Tuple[str, ...], depth: int = 0) -> Optional[Any]:
    """在嵌套 dict / list 里按 key 名找第一个非空值。"""
    if depth > 6:
        return None
    if isinstance(data, dict):
        for key in keys:
            value = data.get(key)
            if value not in (None, '', [], {}):
                return value
        for value in data.values():
            found = _find_key(value, keys, depth + 1)
            if found is not None:
                return found
    elif isinstance(data, list):
        for item in data:
            found = _find_key(item, keys, depth + 1)
            if found is not None:
                return found
    return None


class EnshanAPI:
    """恩山论坛API类"""

    def __init__(self, cookies: str, formhash: Optional[str] = None, user_agent: Optional[str] = None):
        """
        初始化API类

        Args:
            cookies: 用户的Cookie字符串
            formhash: 表单hash值，仅作为自动获取失败时的兜底
            user_agent: 用户代理字符串，可选
        """
        self.cookies = cookies or ''
        self.formhash = (formhash or '').strip()
        self.formhash_source: Optional[str] = None
        self.user_agent = user_agent or (
            'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) '
            'AppleWebKit/537.36 (KHTML, like Gecko) '
            'Chrome/144.0.0.0 Safari/537.36'
        )
        self.sign_url = SIGN_URL
        self.base_url = BASE_URL
        # Session 负责保存 acw_tc 等响应下发的 cookie，后续请求自动携带
        self.session = requests.Session()
        self.session.cookies.update(_parse_cookie_string(self.cookies))
        # 探测过程中是否见到过 WAF 页 / 游客页，用于失败归因
        self._saw_waf = False
        self._saw_guest = False
        # 论坛真实用户名（优先从已登录页面 / 移动端 profile 接口取，取不到就留空）
        self.username: Optional[str] = None

    # ------------------------------------------------------------------ 请求头
    def _page_headers(self, referer: Optional[str] = None) -> Dict[str, str]:
        """GET 页面用请求头。"""
        return {
            'User-Agent': self.user_agent,
            'Accept': (
                'text/html,application/xhtml+xml,application/xml;q=0.9,'
                'image/avif,image/webp,image/apng,*/*;q=0.8'
            ),
            'Accept-Encoding': 'gzip, deflate, br, zstd',
            'Pragma': 'no-cache',
            'Cache-Control': 'no-cache',
            'sec-ch-ua': '"Not(A:Brand";v="8", "Chromium";v="144", "Brave";v="144"',
            'sec-ch-ua-mobile': '?0',
            'sec-ch-ua-platform': '"macOS"',
            'Upgrade-Insecure-Requests': '1',
            'Sec-GPC': '1',
            'Accept-Language': 'zh-CN,zh;q=0.9',
            'Sec-Fetch-Site': 'same-origin',
            'Sec-Fetch-Mode': 'navigate',
            'Sec-Fetch-User': '?1',
            'Sec-Fetch-Dest': 'document',
            'Referer': referer or INDEX_URL,
        }

    def get_headers(self) -> Dict[str, str]:
        """签到 POST 用请求头（Referer 为论坛首页，不再指向被 WAF 拦截的签到页）。"""
        return {
            'User-Agent': self.user_agent,
            'Accept': 'application/json, text/javascript, */*; q=0.01',
            'Accept-Encoding': 'gzip, deflate, br, zstd',
            'Content-Type': 'application/x-www-form-urlencoded; charset=UTF-8',
            'sec-ch-ua-platform': '"macOS"',
            'X-Requested-With': 'XMLHttpRequest',
            'sec-ch-ua': '"Not(A:Brand";v="8", "Chromium";v="144", "Brave";v="144"',
            'sec-ch-ua-mobile': '?0',
            'Sec-GPC': '1',
            'Accept-Language': 'zh-CN,zh;q=0.9',
            'Origin': 'https://www.right.com.cn',
            'Sec-Fetch-Site': 'same-origin',
            'Sec-Fetch-Mode': 'cors',
            'Sec-Fetch-Dest': 'empty',
            'Referer': INDEX_URL,
        }

    # ------------------------------------------------------------- formhash 获取
    @staticmethod
    def extract_formhash(text: str) -> Optional[str]:
        """从 HTML 里提取 formhash。"""
        if not text:
            return None
        for pattern in FORMHASH_PATTERNS:
            match = re.search(pattern, text)
            if match:
                return match.group(1)
        return None

    def _fetch_one(self, name: str, url: str, kind: str) -> Tuple[Optional[str], str]:
        """
        访问一个候选页并尝试取 formhash。

        Returns:
            (formhash 或 None, 归因说明)
        """
        try:
            response = self.session.get(url, headers=self._page_headers(), timeout=30)
        except requests.RequestException as exc:
            logger.warning("%s 请求失败: %s", name, exc)
            return None, 'network'

        text = _decode_text(response)
        if response.headers.get('X-Tengine-Error') or _looks_like_waf(text):
            self._saw_waf = True
            logger.warning("%s 被 WAF 拦截（HTTP %s），跳过", name, response.status_code)
            return None, 'waf'
        if response.status_code >= 400:
            logger.warning("%s 返回 HTTP %s，跳过", name, response.status_code)
            return None, 'http'

        if kind == 'json':
            try:
                payload = response.json()
            except ValueError:
                payload = None
            if isinstance(payload, dict):
                name = _find_key(payload, ('member_username', 'username'))
                if isinstance(name, str) and name.strip():
                    self.username = name.strip()
                formhash = _find_key(payload, ('formhash',))
                if isinstance(formhash, str) and formhash.strip():
                    return formhash.strip(), 'ok'
                message = _find_key(payload, ('message', 'msg', 'error'))
                logger.warning("%s 未返回 formhash: %s", name, str(message)[:120])
                if _looks_like_guest(str(message)):
                    self._saw_guest = True
                return None, 'no_formhash'

        # 游客页面也带一个会话级 formhash（搜索框/登录框），不能当登录态用。
        # 有退出链接里的 formhash 才是已登录的铁证。
        logout_match = re.search(FORMHASH_PATTERNS[0], text)
        if logout_match:
            # 有退出链接 = 已登录，顺手把右上角的真实用户名带出来
            if not self.username:
                self.username = _extract_username(text)
            return logout_match.group(1), 'ok'

        if 'action=logout' not in text and _looks_like_guest(text):
            self._saw_guest = True
            logger.warning("%s 显示未登录/游客页面，cookie 疑似失效", name)
            return None, 'guest'

        formhash = self.extract_formhash(text)
        if formhash:
            return formhash, 'ok'

        if _looks_like_guest(text):
            self._saw_guest = True
            logger.warning("%s 未提取到 formhash，且页面显示未登录", name)
        else:
            logger.warning("%s 未提取到 formhash", name)
        return None, 'no_formhash'

    def get_formhash(self) -> Optional[str]:
        """
        按顺序从未被 WAF 拦截的页面获取 formhash，全部失败才用配置兜底。

        Returns:
            formhash 字符串，全部失败返回 None
        """
        for name, url, kind in FORMHASH_SOURCES:
            formhash, reason = self._fetch_one(name, url, kind)
            if formhash:
                self.formhash = formhash
                self.formhash_source = name
                logger.info("已从「%s」获取 formhash", name)
                return formhash

        if self.formhash:
            self.formhash_source = '配置文件'
            logger.warning("在线获取 formhash 失败，使用配置文件里的 formhash 兜底")
            return self.formhash

        return None

    # ------------------------------------------------------------------ 签到
    def _post_sign(self, formhash: str) -> Dict:
        """发送签到请求并解析结果。"""
        try:
            response = self.session.post(
                self.sign_url,
                headers=self.get_headers(),
                data={'formhash': formhash},
                timeout=30,
            )
        except requests.RequestException as exc:
            return {
                'success': False,
                'reason': 'network',
                'error': f"签到请求失败: {exc}",
            }

        text = _decode_text(response)
        status = response.status_code

        if response.headers.get('X-Tengine-Error') or _looks_like_waf(text):
            return {
                'success': False,
                'reason': 'waf',
                'error': 'WAF拦截：签到接口返回阿里云滑块验证页，可稍后重试',
            }

        if status >= 400:
            return {
                'success': False,
                'reason': 'network' if status >= 500 else 'http',
                'error': f"签到接口返回 HTTP {status}",
            }

        # 先看是不是 JSON
        payload: Optional[Dict[str, Any]] = None
        try:
            parsed = response.json()
            if isinstance(parsed, dict):
                payload = parsed
            else:
                payload = {'data': parsed}
        except ValueError:
            payload = None

        message = ''
        if payload is not None:
            found = _find_key(payload, ('message', 'msg', 'info', 'error', 'errmsg'))
            if isinstance(found, str):
                message = found.strip()

        combined = f"{message} {text[:1000]}"

        if any(marker in combined for marker in GUEST_MARKERS_STRICT):
            return {
                'success': False,
                'reason': 'cookie_invalid',
                'error': 'cookie已失效，请更新',
            }

        already_signed = (
            ('已签到' in combined) or ('已经签到' in combined) or ('已经签过' in combined)
        )
        hit_marker = already_signed or any(marker in combined for marker in SUCCESS_MARKERS)

        # JSON 里明确的 success 布尔值优先，其次才看文案特征
        flag = _find_key(payload, ('success',)) if payload is not None else None
        if isinstance(flag, str):
            flag = flag.strip().lower() in ('true', '1', 'ok', 'success')

        if flag is True or (flag is None and hit_marker) or (flag is False and already_signed):
            return {
                'success': True,
                'reason': 'ok',
                'result': self._build_success_result(payload, message, already_signed, text),
            }

        # 老接口可能只给 code/status；只认 0/200，且正文里不能有失败字样
        if payload is not None and flag is None:
            code = _find_key(payload, ('code', 'status', 'statusCode'))
            combined_lower = combined.lower()
            if str(code) in ('0', '200') and not any(
                marker in combined_lower for marker in ('失败', '错误', 'error')
            ):
                return {
                    'success': True,
                    'reason': 'ok',
                    'result': self._build_success_result(payload, message, already_signed, text),
                }

        snippet = (message or text).strip().replace('\n', ' ')[:120]
        return {
            'success': False,
            'reason': 'unknown',
            'error': f"签到结果无法识别: {snippet}",
        }

    @staticmethod
    def _build_success_result(
        payload: Optional[Dict[str, Any]],
        message: str,
        already_signed: bool,
        text: str,
    ) -> Dict[str, Any]:
        """把插件返回的字段整理成通知里好读的结果。"""
        result: Dict[str, Any] = {}
        if isinstance(payload, dict):
            result.update(payload)

        message = (message or '').strip()
        # 纯文本接口没有 message 字段，正文本身就是文案
        if not message and not isinstance(payload, dict):
            snippet = (text or '').strip()
            if snippet and '<' not in snippet and len(snippet) <= 60:
                message = snippet
        # 只有文案里明确写了“已签到”才算今天已签到；首签接口同样可能返回 credit=0
        already_signed = already_signed or any(
            marker in f"{message} {text[:500]}"
            for marker in ('已签到', '已经签到', '已经签过')
        )

        try:
            credit = int(result.get('credit')) if result.get('credit') not in (None, '') else None
        except (TypeError, ValueError):
            credit = None
        days = result.get('continuous_days')

        if already_signed:
            message = '今日已签到'
        elif credit and credit > 0:
            message = f"签到成功，获得 {credit} 积分"
        elif not message:
            message = '签到成功'
        if days:
            message += f"（连续 {days} 天）"

        result['message'] = message
        if not result.get('raw'):
            result['raw'] = (
                json.dumps(payload, ensure_ascii=False)[:300] if payload else text[:300]
            )
        return result

    def get_credit_snapshot(self) -> Optional[Dict[str, int]]:
        """
        读取当前积分（恩山币 / 积分 等，按页面上的名称）。

        积分页 home.php?mod=spacecp&ac=credit 不在 WAF 拦截范围内，可作为稳定来源。

        Returns:
            Dict[str, int] 例如 {'恩山币': 32, '积分': 0}；失败返回 None
        """
        try:
            response = self.session.get(CREDIT_URL, headers=self._page_headers(), timeout=20)
        except requests.RequestException as exc:
            logger.warning("获取积分失败: %s", exc)
            return None

        text = _decode_text(response)
        if response.headers.get('X-Tengine-Error') or _looks_like_waf(text):
            logger.warning("获取积分被 WAF 拦截（HTTP %s）", response.status_code)
            return None
        if response.status_code >= 400:
            logger.warning("获取积分返回 HTTP %s，跳过", response.status_code)
            return None
        if _looks_like_guest(text):
            logger.warning("获取积分时页面显示未登录/游客")
            return None

        if not self.username:
            self.username = _extract_username(text)

        block = CREDIT_LIST_PATTERN.search(text)
        source = block.group(1) if block else text
        credits: Dict[str, int] = {}
        for name, value in CREDIT_ITEM_PATTERN.findall(source):
            name = name.strip()
            if not name or name in CREDIT_DERIVED_NAMES:
                continue
            try:
                credits[name] = int(value)
            except ValueError:
                continue

        if not credits:
            logger.warning("积分页未解析到积分数据")
            return None
        logger.info("当前积分: %s", _format_credits(credits))
        return credits

    @staticmethod
    def _build_credit_text(
        before: Optional[Dict[str, int]],
        after: Optional[Dict[str, int]],
    ) -> str:
        """拼「获得 X，当前 Y」文案；取积分失败返回“积分获取失败”。"""
        if not after:
            return '积分获取失败'

        current = _format_credits(after)
        deltas = []
        if before:
            for name, value in after.items():
                old = before.get(name)
                if old is None:
                    continue
                diff = value - old
                if diff > 0:
                    deltas.append(f"{name}+{diff}")
                elif diff < 0:
                    deltas.append(f"{name}{diff}")

        if deltas:
            return f"获得 {'、'.join(deltas)}，当前 {current}"
        return f"当前 {current}"

    def sign_in(self) -> Dict:
        """
        执行签到

        Returns:
            Dict: 签到结果
                {
                    'success': bool,   # 是否成功
                    'result': dict,    # 成功时的结果数据（含 message）
                    'error': str,      # 失败时的错误信息
                    'reason': str      # ok / waf / cookie_invalid / network / http / unknown
                }
        """
        logger.info("开始执行恩山论坛签到...")
        self._saw_waf = False
        self._saw_guest = False
        self.username = None

        formhash = self.get_formhash()
        if not formhash:
            if self._saw_guest:
                error_msg = 'cookie已失效，请更新'
                reason = 'cookie_invalid'
            elif self._saw_waf:
                error_msg = 'WAF拦截：获取 formhash 的页面均被拦截，可稍后重试'
                reason = 'waf'
            else:
                error_msg = '未获取到formhash，无法签到'
                reason = 'unknown'
            logger.error(error_msg)
            return {
                'success': False,
                'reason': reason,
                'error': error_msg,
                'username': self.username,
            }

        credit_before = self.get_credit_snapshot()

        logger.info("使用 formhash（来源：%s）提交签到", self.formhash_source or '未知')
        result = self._post_sign(formhash)

        credit_after = None
        if result.get('success'):
            credit_after = self.get_credit_snapshot()
            result['credit_text'] = self._build_credit_text(credit_before, credit_after)
            result['credit_before'] = credit_before
            result['credit_after'] = credit_after

            user_info = self.get_user_info()
            if user_info:
                result['result']['user'] = user_info
            logger.info(
                "恩山论坛签到成功: %s，%s",
                result['result'].get('message'),
                result['credit_text'],
            )
        else:
            logger.error("恩山论坛签到失败: %s", result.get('error'))

        # 昵称统一用论坛站内真实用户名（取不到时由调用方按序号显示）
        if not self.username:
            self.get_user_info()
        result['username'] = self.username
        return result

    def get_user_info(self) -> Dict:
        """
        获取用户信息（尽力而为，失败不影响签到结果）。

        该接口在本站返回的是手机版 HTML 而不是 JSON，两种形态都兼容。

        Returns:
            Dict: {'username': str, 'credits': int, ...}，取不到返回空字典
        """
        try:
            response = self.session.get(
                PROFILE_API_URL,
                headers=self._page_headers(referer=INDEX_URL),
                timeout=20,
            )
        except requests.RequestException:
            return {}

        text = _decode_text(response)
        info: Dict[str, Any] = {}

        try:
            payload = response.json()
        except ValueError:
            payload = None

        if isinstance(payload, dict):
            username = _find_key(payload, ('username', 'member_username'))
            if isinstance(username, str) and username.strip():
                info['username'] = username.strip()
                self.username = username.strip()
            credits = _find_key(payload, ('credits', 'credit'))
            if credits not in (None, ''):
                info['credits'] = credits
            return info

        # HTML 兜底：<title>用户名 的个人资料 - 恩山无线论坛 - 手机版</title>
        match = re.search(r'<title>\s*(.+?)\s*的个人资料', text)
        if match:
            info['username'] = match.group(1).strip()
            if not self.username:
                self.username = info['username']
        return info


# -------------------------- 签到调度 --------------------------
def _is_retryable(result: Dict[str, Any]) -> bool:
    """判断这次失败是否值得重试（WAF 拦截 / 网络抖动才重试，cookie 失效不重试）。"""
    reason = result.get('reason')
    if reason:
        return reason in RETRYABLE_REASONS
    error = result.get('error') or ''
    return any(k in error for k in RETRYABLE_KEYWORDS)


def load_accounts() -> List[Dict[str, Any]]:
    """
    从环境变量 enshanCookie 读取账号。

    多账号用 & 或换行分隔；Cookie 内部本身含 ; 和 =，不能用它们分隔。
    """
    raw = (os.environ.get(ENV_COOKIE_NAME) or '').strip()
    user_agent = (os.environ.get(ENV_UA_NAME) or '').strip() or DEFAULT_UA
    if not raw:
        return []

    parts = [p.strip() for p in re.split(r'[&\r\n]+', raw) if p.strip()]
    return [
        {'cookies': cookie, 'formhash': None, 'user_agent': user_agent}
        for cookie in parts
    ]


def sign_in_single_account(account: Dict[str, Any], index: int = 1) -> Dict[str, Any]:
    """
    单个账号签到（失败按需重试）

    Args:
        account: 账号信息 {'cookies', 'formhash', 'user_agent'}
        index: 账号序号（1 起），取不到论坛用户名时显示“账号N”

    Returns:
        Dict: 签到结果
    """
    # 环境变量里没有备注名，显示名只用论坛真实用户名，取不到退回“账号N”
    label = f"账号{index}"
    cookies = account.get('cookies', '')
    formhash = account.get('formhash', '')
    user_agent = account.get('user_agent')

    logger.info(f"开始执行 {label} 的签到...")

    if not cookies:
        error_msg = "cookie为空"
        logger.error(f"{label} {error_msg}")
        return {
            'account_name': label,
            'display_name': label,
            'index': index,
            'success': False,
            'reason': 'cookie_invalid',
            'error': error_msg,
        }

    last_result: Dict[str, Any] = {}
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            api = EnshanAPI(cookies, formhash, user_agent)
            result = api.sign_in()
        except Exception as e:  # 单账号异常不影响其它账号
            result = {'success': False, 'error': f"签到异常: {e}", 'reason': 'unknown'}

        display = (result.get('username') or '').strip() or label
        result['account_name'] = display
        result['display_name'] = display
        result['index'] = index
        result['attempts'] = attempt
        last_result = result

        if result.get('success'):
            message = ((result.get('result') or {}).get('message') or '').strip()
            credit_text = (result.get('credit_text') or '').strip()
            detail = '，'.join(x for x in (message, credit_text) if x)
            logger.info(f"账号 [{display}] 签到成功 (第 {attempt} 次尝试)：{detail}")
            return result

        error_msg = result.get('error', '未知错误')
        logger.error(f"账号 [{display}] 第 {attempt} 次签到失败: {error_msg}")
        if attempt >= MAX_ATTEMPTS:
            break
        if not _is_retryable(result):
            logger.info(f"账号 [{display}] 该错误不可重试，停止尝试")
            break
        logger.info(
            f"账号 [{display}] 将在 {RETRY_INTERVAL_SECONDS} 秒后重试 "
            f"(第 {attempt + 1}/{MAX_ATTEMPTS} 次)..."
        )
        time.sleep(RETRY_INTERVAL_SECONDS)

    return last_result


def build_summary(results: List[Dict[str, Any]]) -> Tuple[str, str]:
    """构造推送标题与正文（每账号一行）"""
    total = len(results)
    success = sum(1 for r in results if r.get('success'))
    failed = total - success

    title = "恩山论坛签到"
    lines = [
        f"✅ 成功: {success} 个账号",
        f"❌ 失败: {failed} 个账号",
        f"📈 总计: {total} 个账号",
        "",
        "📝 详情:",
    ]
    for result in results:
        name = result.get('display_name') or f"账号{result.get('index', '?')}"
        if result.get('success'):
            api_result = result.get('result') or {}
            message = (api_result.get('message') or '签到成功').strip()
            if len(message) > 80:
                message = message[:80] + "..."
            credit_text = (result.get('credit_text') or '').strip()
            line = f"✅ [{name}] {message}"
            if credit_text:
                line += f"，{credit_text}"
            lines.append(line)
        else:
            error = (result.get('error') or '未知错误').strip()
            if len(error) > 80:
                error = error[:80] + "..."
            lines.append(f"❌ [{name}] {error}")
    return title, "\n".join(lines)


def push_summary(title: str, content: str) -> None:
    """推送汇总结果（没有 notify.py 就只打印）"""
    if ql_send is None:
        logger.info("未加载 notify.py，跳过推送")
        return
    try:
        ql_send(title, content)
        logger.info("✅ 汇总推送发送成功")
    except Exception as e:
        logger.error(f"❌ 汇总推送发送失败: {e}")


def main() -> None:
    start = datetime.now()
    print("=" * 60)
    print("## 恩山论坛签到任务开始")
    print(f"## 开始时间: {start.strftime('%Y-%m-%d %H:%M:%S')}")
    print("=" * 60)

    accounts = load_accounts()
    if not accounts:
        logger.error(
            f"未检测到环境变量 {ENV_COOKIE_NAME}，无法签到。"
            f"\n请在青龙面板「环境变量」里新增 {ENV_COOKIE_NAME}（名称/备注：恩山论坛），"
            f"\n值填浏览器里登录 www.right.com.cn 后的整段 Cookie；"
            f"\n多账号用 & 或换行分隔。"
        )
        print("\n❌ 任务终止：缺少账号变量")
        return

    logger.info(f"共读取到 {len(accounts)} 个账号")

    results: List[Dict[str, Any]] = []
    for i, account in enumerate(accounts, 1):
        logger.info("=" * 60)
        logger.info(f"正在处理第 {i}/{len(accounts)} 个账号")
        results.append(sign_in_single_account(account, index=i))

    end = datetime.now()
    title, content = build_summary(results)
    print("\n" + "=" * 60)
    print(content)
    print("=" * 60)
    print(f"## 结束时间: {end.strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"## 执行耗时: {int((end - start).total_seconds())} 秒")

    push_summary(title, content)


if __name__ == '__main__':
    main()
