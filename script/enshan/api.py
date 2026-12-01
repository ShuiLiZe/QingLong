#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
恩山论坛 API 模块

2026-12-01 重写说明：
    只有签到页 https://www.right.com.cn/forum/erling_qd-sign_in.html 被阿里云 ESA 拦截
    （响应头 X-Tengine-Error: denied by http_security_level_rule），返回的是滑块验证页
    （aliyunCaptcha-sliding-slider / WAF_NC），里面没有 oo=[...] 数组，
    原脚本基于 oo 数组的 JS 解码方案在该页面上完全失效，拿不到 formhash。

    现在改为：
    1. formhash 从同站未被拦截的页面获取（论坛首页 → 积分页 → 移动端 profile 接口），
       配置里的 formhash 只作最后兜底；
    2. 签到请求不再访问 erling_qd-sign_in.html，直接 POST 签到接口，Referer 为论坛首页；
    3. 全程使用 requests.Session，保留 acw_tc 等响应下发的 cookie；
    4. 判定基于真实响应内容：成功 / 今日已签到 / WAF 拦截（可重试）/ cookie 失效（不可重试）。
"""

import json
import logging
import re
from typing import Any, Dict, Optional, Tuple

import requests

logger = logging.getLogger(__name__)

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
