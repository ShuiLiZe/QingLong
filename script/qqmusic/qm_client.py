#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""QQ音乐签到脚本 · 协议层。

三条通道，互不干扰，各管一段业务：

  signed  https://u6.y.qq.com/cgi-bin/musics.fcg?sign=zzc...
          h5 通道：comm 里放 g_tk(time33 变体) + Cookie(qm_keyst)。
          会员福利站、任务中心、星愿、月度好礼全在 vipcgi/lvz 下，走这条。

  mina    https://u.y.qq.com/cgi-bin/musicu.fcg
          小程序通道：comm 里放 authst=musickey，**不需要签名**。
          金币中心签到、用户昵称走这条（source: MaYIHEI/paperclip 的 qqmusic.js）。

  app     https://u6.y.qq.com/cgi-bin/musics.fcg?_webcgikey=...&sign=zzc...
          App 活动中心：comm.mesh_devops 指定后台服务名。
          每日任务列表 / 任务领奖走这条（ct=23, mesh=DevopsBase）。

凭证生命周期（qm_keyst 约 72h）：
  refresh() 用 QQConnectLogin.LoginServer/QQLogin 换新 key，滚动写进
  <数据目录>/qmkey_<uin>.txt（0600）。旧 key 不吊销，可无限续。
  续期后的 key 优先于环境变量；--fresh 强制用环境变量里的新 key。
"""

from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from base64 import b64encode
from hashlib import sha1
from pathlib import Path

from qm_base import (
    API_MINA,
    API_SIGNED,
    API_SIGNED_FALLBACK,
    CODE_AUTH_INVALID,
    CODE_LOGIN_EXPIRED,
    MINA_APPID,
    UA_MINA,
    UA_WEB,
    Account,
    SilentLog,
    clean_nick,
    mask,
    now_cn,
    read_json,
    redact,
    sleep,
    write_json,
)


# --------------------------------------------------------------------------
# 异常
# --------------------------------------------------------------------------

class QMError(RuntimeError):
    """业务/协议错误。code 保留接口返回值，便于上层判断。"""

    def __init__(self, message: str, code=None, payload=None):
        super().__init__(message)
        self.code = code
        self.payload = payload or {}


class LoginExpired(QMError):
    """登录态失效：只有换新 qm_keyst 能救，重试无意义。"""


# --------------------------------------------------------------------------
# 签名算法
# --------------------------------------------------------------------------

def time33(s: str) -> int:
    """DJB2 变体，u6 通道的 comm.g_tk。"""
    h = 5381
    for ch in s:
        h += (h << 5) + ord(ch)
        h &= 0xFFFFFFFF
    return h & 0x7FFFFFFF


def zzc(payload: str) -> str:
    """u6 通道请求签名（算法出处见 THIRD_PARTY_NOTICES.md）。

    SHA1 → 固定位置抽字符 → 异或表生成 20 字节 → base64 去掉 [\\/+=] → 小写。
    """
    digest = sha1(payload.encode()).hexdigest().upper()
    p1 = "".join(digest[i] for i in (23, 14, 6, 36, 16, 7, 19))
    p2 = "".join(digest[i] for i in (16, 1, 32, 12, 19, 27, 8, 5))
    p3 = bytes(v ^ int(digest[i * 2:i * 2 + 2], 16) for i, v in enumerate((
        89, 39, 179, 150, 218, 82, 58, 252, 177, 52,
        186, 123, 120, 64, 242, 133, 143, 161, 121, 179,
    )))
    return "zzc{}{}{}".format(
        p1, re.sub(rb"[\\\\/+=]", b"", b64encode(p3)).decode(), p2
    ).lower()


# --------------------------------------------------------------------------
# 客户端
# --------------------------------------------------------------------------

class QMClient:
    """一个账号一个实例；凭证、昵称、缓存都挂在实例上。"""

    def __init__(self, account: Account, cache_dir: Path, log=None,
                 debug: bool = False, fresh: bool = False, retry: int = 2):
        self.account = account
        self.uin = str(account.uin).strip()
        self.key = str(account.key).strip()
        self.cache_dir = Path(cache_dir)
        self.cache_file = self.cache_dir / "qmkey_{}.txt".format(self.uin)
        self.profile_file = self.cache_dir / "profile_{}.json".format(self.uin)
        self.log = log or SilentLog()
        self.debug = debug
        self.retry = retry
        self.refresh_key = ""
        self.login_type = ""
        self.nick = ""
        self._profile_loaded = False
        if not fresh:
            cached = self._read_cache()
            if cached:
                self.key = cached["key"]
                self.refresh_key = cached.get("refresh_key", "")
                self.login_type = cached.get("login_type", "")
                self.log("凭证", "uin={} 使用缓存中续期后的 key".format(mask(self.uin)))

    # --- 缓存 --------------------------------------------------------------
    def _read_cache(self):
        """缓存格式：第 1 行新 key，第 2 行 JSON（refresh_key / openid / access_token / saved_at）。"""
        try:
            lines = self.cache_file.read_text(encoding="utf-8").splitlines()
        except OSError:
            return None
        if not lines:
            return None
        key = lines[0].strip()
        if not key or not key.startswith("Q_H_L_"):
            return None
        meta = {}
        if len(lines) > 1:
            try:
                meta = json.loads(lines[1]) or {}
            except ValueError:
                meta = {}
        meta["key"] = key
        return meta

    def _save_cache(self) -> None:
        meta = {
            "refresh_key": self.refresh_key,
            "login_type": self.login_type,
            "saved_at": int(time.time()),
            "saved_at_cn": now_cn().strftime("%Y-%m-%d %H:%M:%S"),
        }
        try:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            self.cache_file.write_text(
                self.key + "\n" + json.dumps(meta, ensure_ascii=False, separators=(",", ":")),
                encoding="utf-8")
            try:
                os.chmod(self.cache_file, 0o600)
            except OSError:
                pass
        except OSError as exc:
            self.log("凭证", "缓存写入失败（不影响本次运行）：{}".format(exc))

    # --- HTTP --------------------------------------------------------------
    def _cookie(self) -> str:
        return "qm_keyst={k}; qqmusic_key={k}; p_lskey={k}; uin=o{u}".format(
            k=self.key, u=self.uin)

    def _open(self, url: str, data, headers: dict, tag: str) -> str:
        last = None
        for attempt in range(self.retry + 1):
            try:
                req = urllib.request.Request(url, data=data, headers=headers)
                with urllib.request.urlopen(req, timeout=20) as resp:
                    raw = resp.read().decode("utf-8", "replace")
                self.log.raw("RAW/" + tag, raw)
                return raw
            except urllib.error.HTTPError as exc:
                last = exc
                # 4xx 是请求本身的问题，重试没用
                if 400 <= exc.code < 500 and exc.code not in (408, 429):
                    break
            except Exception as exc:                     # noqa: BLE001 网络层任何异常都重试
                last = exc
            if attempt < self.retry:
                self.log("网络", "{} 第 {} 次失败（{}），2s 后重试".format(tag, attempt + 1, redact(last)))
                sleep(2 * (attempt + 1))
        raise QMError("{} 请求失败（重试 {} 次）：{}".format(tag, self.retry, redact(last)))

    def _signed_request(self, tail: str, body, headers: dict, tag: str) -> str:
        """签名通道请求：主站（u6）网络层失败时自动切 u.y 镜像。

        镜像和主站收同一套 comm/sign 参数，只有 host 不同。只在**网络层**失败时切换；
        业务码（包括 2000 登录失效）原样往上抛，避免把「凭证错」误判成「站点挂了」。
        """
        urls = [API_SIGNED + tail]
        if API_SIGNED_FALLBACK and API_SIGNED_FALLBACK != API_SIGNED:
            urls.append(API_SIGNED_FALLBACK + tail)
        # 主站一旦网络层不可达就「粘住」镜像 30 分钟，避免每次请求都白等两轮重试
        if len(urls) > 1 and time.time() < getattr(self, "_mirror_until", 0):
            urls.reverse()
        last = None
        for idx, url in enumerate(urls):
            try:
                raw = self._open(url, body, headers, tag)
                if len(urls) > 1 and url.startswith(API_SIGNED_FALLBACK) and idx == 0:
                    self._mirror_until = time.time() + 1800
                return raw
            except QMError as exc:
                last = exc
                if idx + 1 < len(urls):
                    host = urllib.parse.urlparse(urls[-1]).netloc
                    self.log("网络", "{} 主站不可达（{}），改用镜像 {} 重试".format(
                        tag, redact(str(exc))[:90], host))
                    if len(urls) > 1:
                        self._mirror_until = time.time() + 1800
        raise last

    @staticmethod
    def _pick(payload: dict, req_key: str) -> dict:
        """从回包里取业务节点：优先 req_key，兼容 req1 / 模块名直挂两种老格式。"""
        node = payload.get(req_key)
        if isinstance(node, dict):
            return node
        if isinstance(payload.get("req1"), dict):
            return payload["req1"]
        for value in payload.values():
            if isinstance(value, dict) and ("data" in value or "code" in value):
                return value
        return {}

    def _check(self, payload: dict, node: dict, tag: str) -> dict:
        """统一判定登录态：外层 code 与业务 code 都要看。

        2000 是常规的「登录态失效」；1000 是凭证本身不合法（抓错了/被服务端判死），
        这两种都当凭证问题往上抛，交给上层触发续期或提示重抓，而不是当普通业务失败吞掉。
        """
        outer = payload.get("code")
        inner = node.get("code")
        if outer == CODE_LOGIN_EXPIRED or inner == CODE_LOGIN_EXPIRED:
            raise LoginExpired("登录态失效（code 2000）：qm_keyst 已过期，需要重新抓取", 2000)
        if CODE_AUTH_INVALID in (outer, inner):
            raise LoginExpired("凭证无效（code {}）：qm_keyst 不是有效的登录态".format(
                CODE_AUTH_INVALID), CODE_AUTH_INVALID)
        if outer not in (0, None) or inner not in (0, None):
            raise QMError("{} 鉴权失败（outer={} inner={}）".format(tag, outer, inner),
                          inner or outer, payload)
        return node

    # --- 通道 --------------------------------------------------------------
    def signed(self, module: str, method: str, param: dict | None = None,
               req_key: str = "req_0", comm_extra: dict | None = None,
               cgi_key: str = "") -> dict:
        """h5 签名通道。返回 req_0 节点（含 data）。"""
        comm = {
            "g_tk": time33(self.key), "uin": int(self.uin),
            "format": "json", "inCharset": "utf-8", "outCharset": "utf-8",
            "notice": 0, "platform": "h5", "needNewCode": 1, "ct": 23, "cv": 0,
        }
        if comm_extra:
            comm.update(comm_extra)
        body = json.dumps({
            "comm": comm,
            req_key: {"module": module, "method": method, "param": param or {}},
        }, separators=(",", ":"))
        if cgi_key:                       # App 端会在 URL 里带上 cgi 名，部分接口缺它会 100018
            tail = "?_webcgikey={}&_={}&sign={}".format(cgi_key, int(time.time() * 1000), zzc(body))
        else:
            tail = "?_={}&sign={}".format(int(time.time() * 1000), zzc(body))
        headers = {
            "Content-Type": "application/x-www-form-urlencoded",
            "Cookie": self._cookie(),
            "Referer": "https://y.qq.com/",
            "Origin": "https://y.qq.com",
            "User-Agent": UA_WEB,
        }
        raw = self._signed_request(tail, body.encode(), headers, method)
        try:
            payload = json.loads(raw)
        except ValueError:
            raise QMError("{} 响应不是 JSON：{}".format(method, redact(raw[:160])))
        node = self._pick(payload, req_key)
        return self._check(payload, node, method)

    def mina(self, module: str, method: str, param: dict | None = None,
             req_key: str = "req_0") -> dict:
        """小程序通道：comm.authst 鉴权，无签名。返回 req_0 节点。"""
        return self.raw_body({
            "comm": self._mina_comm(),
            req_key: {"module": module, "method": method, "param": param or {}},
        }, req_key, method)

    def _mina_comm(self) -> dict:
        return {
            "uin": int(self.uin), "authst": self.key, "mina": 1,
            "appid": MINA_APPID, "ct": 29, "cv": 0, "format": "json",
        }

    def app(self, module: str, method: str, param: dict | None = None,
            ct: int = 23, cv: int = 0, mesh: str = "DevopsBase",
            cgi_key: str = "", req_key: str = "req_0") -> dict:
        """App 活动中心通道（ct/mesh_devops 决定后台服务），返回 req_0 节点。"""
        comm = {
            "g_tk": time33(self.key), "uin": int(self.uin), "format": "json",
            "inCharset": "utf-8", "outCharset": "utf-8", "notice": 0,
            "platform": "h5", "needNewCode": 1, "ct": ct, "cv": cv,
        }
        if mesh:
            comm["mesh_devops"] = mesh
        body = json.dumps({
            "comm": comm,
            req_key: {"module": module, "method": method, "param": param or {}},
        }, separators=(",", ":"))
        tail = "?_webcgikey={}&_={}&sign={}".format(
            urllib.parse.quote(cgi_key or method), int(time.time() * 1000), zzc(body))
        headers = {
            "Content-Type": "application/x-www-form-urlencoded",
            "Cookie": "uin=o{}; qm_keyst={}".format(self.uin, self.key),
            "Referer": "https://y.qq.com/",
            "Origin": "https://y.qq.com",
            "User-Agent": UA_WEB,
        }
        raw = self._signed_request(tail, body.encode(), headers, method)
        try:
            payload = json.loads(raw)
        except ValueError:
            raise QMError("{} 响应不是 JSON：{}".format(method, redact(raw[:160])))
        node = self._pick(payload, req_key)
        return self._check(payload, node, method)

    def multi(self, calls, channel: str = "mina", ct: int = 23, cv: int = 0,
              mesh: str = "DevopsBase") -> dict:
        """一次请求塞多个 req_N（签到状态 + 任务列表这种），返回 {req_key: node}。

        外层 code 判定登录态；单个节点的 code 交给调用方判断（有的节点失败不影响别的）。
        """
        if channel == "mina":
            comm = self._mina_comm()
            url = API_MINA
            headers = {
                "Content-Type": "application/json",
                "Accept": "application/json",
                "Cookie": self._cookie(),
                "Referer": "https://y.qq.com/",
                "User-Agent": UA_MINA,
            }
        else:
            comm = {
                "g_tk": time33(self.key), "uin": int(self.uin), "format": "json",
                "inCharset": "utf-8", "outCharset": "utf-8", "notice": 0,
                "platform": "h5", "needNewCode": 1, "ct": ct, "cv": cv,
            }
            if mesh:
                comm["mesh_devops"] = mesh
            headers = {
                "Content-Type": "application/x-www-form-urlencoded",
                "Cookie": self._cookie(),
                "Referer": "https://y.qq.com/",
                "Origin": "https://y.qq.com",
                "User-Agent": UA_WEB,
            }
        body: dict = {"comm": comm}
        for req_key, module, method, param in calls:
            body[req_key] = {"module": module, "method": method, "param": param or {}}
        payload_text = json.dumps(body, separators=(",", ":"))
        tag = calls[0][2] if calls else "multi"
        if channel == "mina":
            raw = self._open(API_MINA, payload_text.encode(), headers, tag)
        else:
            tail = "?_webcgikey={}&_={}&sign={}".format(
                urllib.parse.quote(tag), int(time.time() * 1000), zzc(payload_text))
            raw = self._signed_request(tail, payload_text.encode(), headers, tag)
        try:
            payload = json.loads(raw)
        except ValueError:
            raise QMError("{} 响应不是 JSON：{}".format(tag, redact(raw[:160])))
        outer = payload.get("code")
        if outer == CODE_LOGIN_EXPIRED:
            raise LoginExpired("登录态失效（code 2000）", 2000)
        if outer == CODE_AUTH_INVALID:
            raise LoginExpired("凭证无效（code 1000）", CODE_AUTH_INVALID)
        if outer not in (0, None):
            raise QMError("{} 外层鉴权失败（code={}）".format(tag, outer), outer, payload)
        nodes = {req_key: (payload.get(req_key) or {}) for req_key, *_ in calls}
        inner_codes = [n.get("code") for n in nodes.values() if isinstance(n, dict)]
        if inner_codes and all(code == CODE_AUTH_INVALID for code in inner_codes):
            raise LoginExpired("凭证无效（code 1000）：qm_keyst 不是有效的登录态",
                               CODE_AUTH_INVALID)
        return nodes

    def raw_body(self, body: dict, req_key: str, tag: str) -> dict:
        """任意 body 直发（多层 req_0/req_1 合并查询、模块名直挂都靠它）。"""
        payload_text = json.dumps(body, separators=(",", ":"))
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "Cookie": self._cookie(),
            "Referer": "https://y.qq.com/",
            "User-Agent": UA_MINA,
        }
        raw = self._open(API_MINA, payload_text.encode(), headers, tag)
        try:
            payload = json.loads(raw)
        except ValueError:
            raise QMError("{} 响应不是 JSON：{}".format(tag, redact(raw[:160])))
        node = self._pick(payload, req_key)
        return self._check(payload, node, tag)

    # --- 续期 --------------------------------------------------------------
    def refresh(self) -> bool:
        """用当前 musickey 换新 key。失败不抛异常：沿用旧 key 继续跑。"""
        # 只用 musickey + expired_in：这是底稿 cbywyz/ha-qqmusic-checkin 实测可无限续的组合。
        # refresh_key 是 App 抓包才有的长期凭据，我们从 `uin#qm_keyst` 拿不到，故不混用。
        param = {"expired_in": 7776000, "musicid": int(self.uin), "musickey": self.key}
        result = self._qq_login(param)
        new_key = result.get("musickey") or result.get("musickey_") or ""
        if isinstance(result.get("data"), dict):        # 老格式 data.musickey
            new_key = new_key or result["data"].get("musickey", "")
        if new_key and new_key != self.key:
            self.key = new_key
            self.refresh_key = result.get("refresh_key") or self.refresh_key
            self._save_cache()
            self.log("续期", "musickey 已刷新并写入 {}".format(self.cache_file.name))
            return True
        if new_key == self.key:
            self._save_cache()
            self.log("续期", "key 未变化（服务端认为仍在有效期）")
            return True
        self.log("续期", "未取得新 key，沿用当前 key（失效时需重新抓包）")
        return False

    def _qq_login(self, param: dict, tag: str = "refresh") -> dict:
        data_str = json.dumps({"req1": {
            "module": "QQConnectLogin.LoginServer", "method": "QQLogin", "param": param,
        }}, separators=(",", ":"))
        tail = "?sign={}&format=json&inCharset=utf8&outCharset=utf-8&data={}".format(
            zzc(data_str), urllib.parse.quote(data_str))
        headers = {
            "Cookie": self._cookie(), "Referer": "https://y.qq.com/",
            "Origin": "https://y.qq.com", "User-Agent": UA_WEB,
        }
        try:
            raw = self._signed_request(tail, None, headers, "QQLogin/" + tag)
            payload = json.loads(raw)
        except Exception as exc:                        # noqa: BLE001 续期失败不影响主流程
            self.log("续期", "{} 请求异常（沿用当前 key）：{}".format(tag, redact(exc)))
            return {}
        node = self._pick(payload, "req1")
        data = node.get("data") or {}
        if not isinstance(data, dict):
            return {}
        return data

    # --- 账号信息 ----------------------------------------------------------
    def profile(self, live: bool = True) -> dict:
        """取昵称/会员状态。失败退到本地缓存，再失败用「账号N」。"""
        if self._profile_loaded:
            return self._profile
        cached = read_json(self.profile_file, {}) or {}
        info = {}
        if live:
            info = self._fetch_profile()
        if not info and cached:
            info = {"nick": cached.get("nick", ""), "from_cache": True}
        if not info:
            info = {"nick": ""}
        info["nick"] = clean_nick(info.get("nick"))
        self._profile = info
        if info.get("nick"):
            self.nick = info["nick"]
            self.account.nick = info["nick"]
            write_json(self.profile_file, {"nick": info["nick"], "ts": int(time.time())})
        self._profile_loaded = True
        return info

    _profile: dict = {}

    def _fetch_profile(self) -> dict:
        # 候选 1：小程序通道 GetLoginUserInfo（回包 data.info.nick）
        try:
            node = self.mina("music.UserInfo.userInfoServer", "GetLoginUserInfo", {},
                             req_key="music.UserInfo.userInfoServer")
            data = node.get("data") or {}
            if isinstance(data, dict):
                found = _find_nick(data)
                if found:
                    return {"nick": found, "raw": data}
        except LoginExpired:
            raise
        except QMError as exc:
            self.log("账号", "昵称接口(小程序)不可用：{}".format(redact(exc)))
        # 候选 2：h5 签名通道
        try:
            node = self.signed("music.UserInfo.userInfoServer", "GetUserInfo",
                               {"userinfo": {"uin": int(self.uin), "type": 1}})
            found = _find_nick(node.get("data") or {})
            if found:
                return {"nick": found}
        except LoginExpired:
            raise
        except QMError as exc:
            self.log("账号", "昵称接口(h5)不可用：{}".format(redact(exc)))
        return {}

    # --- 体检 --------------------------------------------------------------
    def verify(self) -> tuple:
        """只读校验凭证：返回 (valid, 说明)。code 2000 才算失效。"""
        try:
            node = self.mina("music.UserInfo.userInfoServer", "GetLoginUserInfo", {},
                             req_key="music.UserInfo.userInfoServer")
            data = node.get("data") or {}
            nick = _find_nick(data) or ""
            return True, "凭证有效" + ("（{}）".format(nick) if nick else "")
        except LoginExpired as exc:
            return False, str(exc)
        except QMError as exc:
            # 昵称接口不通不代表 key 废了，再用福利站签到查询探一次（只读）
            try:
                self.signed("music.vipcgi.RenewalPlaySignInCgi", "GetMonthSignInData",
                            {"month": int(now_cn().strftime("%Y%m"))})
                return True, "凭证可用（昵称接口异常：{}）".format(redact(exc))
            except LoginExpired as exc2:
                return False, str(exc2)
            except QMError as exc2:
                return False, "无法确认凭证状态：{}".format(redact(exc2))


def _find_nick(data) -> str:
    """在回包里找昵称：nick / nickname / name，限深度 4，避免扫大对象。"""
    wanted = ("nick", "nickname", "nickName", "name")
    stack = [(data, 0)]
    while stack:
        node, depth = stack.pop(0)
        if depth > 4:
            continue
        if isinstance(node, dict):
            for key in wanted:
                value = node.get(key)
                if isinstance(value, str) and value.strip():
                    if key == "name" and not node.get("uin") and not node.get("logo"):
                        continue          # name 太泛，得有 uin/logo 佐证才认
                    return value.strip()
            for value in node.values():
                if isinstance(value, (dict, list)):
                    stack.append((value, depth + 1))
        elif isinstance(node, list):
            for value in node[:10]:
                if isinstance(value, (dict, list)):
                    stack.append((value, depth + 1))
    return ""
