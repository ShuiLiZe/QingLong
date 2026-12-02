#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""QQ音乐签到脚本 · 基础层（常量 / 脱敏 / 日志 / 环境变量 / 缓存目录）。

本文件被 qqmusic_checkin.py 导入，**不要**在头部写 cron 注释：
青龙对 script/ 目录下所有 .py 做 AutoAddCron 扫描，辅助模块带 cron 会多建一条任务。

设计约束
  * 纯标准库，不引入 requests（青龙里换个镜像也能跑）。
  * 所有时间按北京时间算（容器多为 UTC，早上 8 点前会把日期算成昨天）。
  * 日志只输出脱敏后的凭证，任何异常路径都不打印明文 qm_keyst。
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

# --------------------------------------------------------------------------
# 常量
# --------------------------------------------------------------------------

SCRIPT_DIR = Path(__file__).resolve().parent
REPO_ROOT = SCRIPT_DIR.parent.parent          # ShuiLiZe/QingLong 仓库根目录

# 青龙容器里 /ql/data 是持久卷（容器重建不丢）；本地或其它环境退到脚本同级 data/
QL_PERSIST_DIR = Path("/ql/data")
DEFAULT_DATA_DIR = QL_PERSIST_DIR / "qqmusic" if QL_PERSIST_DIR.is_dir() else SCRIPT_DIR / "data"

CN_TZ = timezone(timedelta(hours=8))

# h5 通道（签名 + Cookie）：会员福利站那一整套 vipcgi
API_SIGNED = os.environ.get("QQMUSIC_API_SIGNED") or "https://u6.y.qq.com/cgi-bin/musics.fcg"
# u6 在部分网络/代理下 TLS 握手会被掐（SSL: UNEXPECTED_EOF），u.y 同一套签名接口可作镜像兜底
API_SIGNED_FALLBACK = (os.environ.get("QQMUSIC_API_SIGNED_FALLBACK")
                       or "https://u.y.qq.com/cgi-bin/musics.fcg")
# 小程序通道（comm.authst，无签名）：金币中心 / 活动中心 / 用户信息
API_MINA = os.environ.get("QQMUSIC_API_MINA") or "https://u.y.qq.com/cgi-bin/musicu.fcg"

UA_WEB = "QQMusic 20090008(android 15)"
UA_MINA = ("Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 "
           "(KHTML, like Gecko) MicroMessenger/8.0 miniProgram")
MINA_APPID = os.environ.get("QQMUSIC_MINA_APPID") or "wxada7aab80ba27074"

# 活动 ID：腾讯会换，抓包拿到新值时用环境变量覆盖，不必改代码
COIN_SIGN_ACT_ID = os.environ.get("QQMUSIC_COIN_ACT_ID") or "Z25hHGi"
COIN_SIGN_SCENE_ID = os.environ.get("QQMUSIC_COIN_SCENE_ID") or "2"
DAILY_TASK_ACT_ID = os.environ.get("QQMUSIC_DAILY_TASK_ACT_ID") or "Z1NRf2o"
LOTTERY_SIGN_ACT_ID = os.environ.get("QQMUSIC_LOTTERY_ACT_ID") or "Z156KEu"
COIN_LOTTERY_PLAY_ID = os.environ.get("QQMUSIC_COIN_LOTTERY_PLAY_ID") or "PR-Lottery-20240408-33489273491"

# 每日任务楼层（App「金币中心 → 每日任务」）：主页面优先，拿不到再退旧页面
DAILY_TASK_PAGES = (
    ("18NtBy", [193]),
    ("songpopup", [85]),
)

CODE_OK = 0
CODE_ALREADY_SIGNED = 14822150       # 福利站签到：今日已签
CODE_COUPON_CLAIMED = 14816772       # 星愿礼券：今日已领
CODE_COIN_TASK_CLAIMED = 100004      # 金币中心：奖励已领过（重复领时的正常回包）
CODE_LOGIN_EXPIRED = 2000            # 登录态失效
CODE_AUTH_INVALID = 1000             # 凭证本身不合法（内核鉴权失败，非业务错误）

SENSITIVE_RE = re.compile(r"Q_H_L_[A-Za-z0-9_\-=+/]{6,}")
UIN_RE = re.compile(r"\buin=o?(\d{5,12})")
NICK_RE = re.compile(r"[\x00-\x1f]")

# 模块开关：默认全开，coin_lottery_draw 消耗金币所以默认关
DEFAULT_MODULES = {
    "task_center_sign": True,    # 任务中心每日签到（成长值）
    "vip_sign": True,            # 福利站每日签到
    "coupon": True,              # 星愿礼券
    "incentives": True,          # 星愿赛季旅程激励
    "month_milestone": True,     # 月签满 28 天里程碑
    "monthly_gift": True,        # 月度好礼池
    "vip_lottery": True,         # 会员臻享抽奖（有券才抽）
    "coin_sign": True,           # 金币中心签到 + 领当日签到奖励
    "coin_lottery_sign": True,   # 金币抽奖活动签到（附属签到）
    "daily_task_claim": True,    # 领取「已完成」的每日任务奖励
    "coin_lottery_draw": False,  # 金币抽奖（消耗金币，默认关，需显式开启）
    "app_task_claim": True,      # App 金币中心/活动中心全部「可领」任务
    "app_task_report": False,    # App 行为类任务（服务端 100018 拒绝，需真机计数）
    "app_ad_task": False,        # App 看视频类任务（需真机广告计时，同上）
}

MODULE_LABELS = {
    "task_center_sign": "任务中心签到",
    "vip_sign": "福利站签到",
    "coupon": "星愿礼券",
    "incentives": "旅程激励",
    "month_milestone": "月里程碑",
    "monthly_gift": "月度好礼",
    "vip_lottery": "臻享抽奖",
    "coin_sign": "金币中心签到",
    "coin_lottery_sign": "金币抽奖签到",
    "daily_task_claim": "每日任务领奖",
    "coin_lottery_draw": "金币抽奖",
    "app_task_claim": "App任务领奖",
    "app_task_report": "App行为任务",
    "app_ad_task": "App看视频任务",
}


def now_cn() -> datetime:
    """北京时间。容器系统时区不可信，签到日期必须用它。"""
    return datetime.now(CN_TZ)


# --------------------------------------------------------------------------
# 脱敏
# --------------------------------------------------------------------------

def redact(value) -> str:
    """把 qm_keyst / uin 从任意文本里抹掉，日志与通知只能看到脱敏结果。"""
    text = str(value)
    text = SENSITIVE_RE.sub(lambda m: "Q_H_L_***" + m.group(0)[-4:], text)
    text = UIN_RE.sub(lambda m: "uin=" + mask(m.group(1)), text)
    text = re.sub(r'"(qm_keyst|qqmusic_key|p_lskey)"\s*:\s*"[^"]*"',
                  r'"\1":"***"', text)
    return text


def mask(uin) -> str:
    """uin 展示用：54***321，够区分账号又不可逆。"""
    s = str(uin or "").strip()
    if len(s) <= 4:
        return s or "?"
    if len(s) <= 7:
        return s[:2] + "***" + s[-2:]
    return s[:3] + "***" + s[-3:]


def clean_nick(raw) -> str:
    """昵称清洗：去控制字符、限长，防止接口回包把日志撑爆。"""
    s = NICK_RE.sub("", str(raw or "")).strip()
    return s[:24]


# --------------------------------------------------------------------------
# 日志
# --------------------------------------------------------------------------

class Logger:
    """统一日志：时间戳 + [标签] + 脱敏正文；可选落文件。"""

    def __init__(self, log_file: Path | None = None, debug: bool = False):
        self.debug_enabled = debug
        self.log_file = log_file
        if log_file:
            try:
                log_file.parent.mkdir(parents=True, exist_ok=True)
            except OSError:
                self.log_file = None

    def __call__(self, tag: str, msg: str) -> None:
        line = "[{}] [{}] {}".format(now_cn().strftime("%m-%d %H:%M:%S"), tag, redact(msg))
        print(line, flush=True)
        self._file(line)

    def raw(self, tag: str, raw: str) -> None:
        """--debug 时打印响应原文（已脱敏），平时完全不落盘。"""
        if not self.debug_enabled:
            return
        body = redact(raw)
        if len(body) > 1200:
            body = body[:1200] + "…(截断)"
        line = "[{}] [{}] {}".format(now_cn().strftime("%m-%d %H:%M:%S"), tag, body)
        print(line, flush=True)
        self._file(line)

    def warn(self, msg: str, tag: str = "警告") -> None:
        """qm_app 等模块按 log.warn(...) 调用；Logger 是 __call__ 风格，这里补个别名。"""
        self(tag, msg)

    def _file(self, line: str) -> None:
        if not self.log_file:
            return
        try:
            with self.log_file.open("a", encoding="utf-8") as fh:
                fh.write(line + "\n")
        except OSError:
            self.log_file = None


class SilentLog:
    """给探活/静默场景用的空日志器。"""

    debug_enabled = False

    def __call__(self, tag: str, msg: str) -> None:
        pass

    def raw(self, tag: str, raw: str) -> None:
        pass

    def warn(self, msg: str, tag: str = "警告") -> None:
        pass


# --------------------------------------------------------------------------
# 结果结构
# --------------------------------------------------------------------------

@dataclass
class Result:
    key: str
    name: str
    ok: bool
    detail: str
    gained: int = 0                     # 成长值
    coins: int = 0                      # 金币
    skipped: bool = False               # 只读模式 / 模块关闭
    extra: dict = field(default_factory=dict)

    def __str__(self) -> str:
        return "{}：{}".format(self.name, self.detail)


# --------------------------------------------------------------------------
# 环境变量 / 账号解析
# --------------------------------------------------------------------------

@dataclass
class Account:
    uin: str
    key: str
    name: str = ""            # 环境变量里的备注
    nick: str = ""            # 接口实时昵称
    index: int = 1

    @property
    def display(self) -> str:
        """日志/推送里的账号名：备注 > 接口昵称 > 账号N。"""
        return self.name or self.nick or "账号{}".format(self.index)


def _split_ck_line(line: str):
    """解析一行 QQMUSIC_CK：`uin#qm_keyst` 或 `备注#uin#qm_keyst`。

    容忍：全角＃、多余空格、`uin#key#备注` 这种写反的三段（备注里不会有 Q_H_L_）。
    """
    s = line.replace("＃", "#").strip()
    if not s or s.startswith("#"):
        return None
    parts = [p.strip() for p in s.split("#")]
    parts = [p for p in parts if p != ""]
    if len(parts) < 2:
        return None
    if len(parts) == 2:
        uin, key = parts
        return ("", uin, key)
    # 三段：找出像 key 的那段，其余拼成备注
    key_idx = next((i for i, p in enumerate(parts) if p.startswith("Q_H_L_")), None)
    if key_idx is None:
        key_idx = len(parts) - 1
    key = parts[key_idx]
    rest = [p for i, p in enumerate(parts) if i != key_idx]
    # 剩下里以纯数字开头且长度 >=5 的当 uin
    uin_idx = next((i for i, p in enumerate(rest) if p.isdigit()), 0)
    uin = rest[uin_idx]
    name = "#".join(p for i, p in enumerate(rest) if i != uin_idx)
    return (name, uin, key)


def load_accounts(log=None) -> list:
    """读 QQMUSIC_CK（推荐），兼容旧的 QM_KEY / QM_UIN。

    返回去重后的 Account 列表；顺序即推送里的账号顺序。
    """
    log = log or SilentLog()
    raw = os.environ.get("QQMUSIC_CK") or os.environ.get("QM_CK") or ""
    entries = []
    for line in raw.replace("\\n", "\n").splitlines():
        parsed = _split_ck_line(line)
        if not parsed:
            continue
        name, uin, key = parsed
        uin = uin.lstrip("oO")
        if not uin.isdigit():
            log("配置", "跳过一行 QQMUSIC_CK：uin 不是数字（{}）".format(mask(uin)))
            continue
        if not key.startswith("Q_H_L_") and len(key) < 20:
            log("配置", "跳过一行 QQMUSIC_CK：qm_keyst 长度异常（{}…）".format(key[:6]))
            continue
        entries.append((name, uin, key))

    if not entries:
        # 旧格式兜底：QM_KEY 多行（每行一个 key）+ QM_UIN（单行或与 key 逐行对应）
        keys = [k.strip() for k in (os.environ.get("QM_KEY") or "").splitlines() if k.strip()]
        uins = [u.strip().lstrip("oO") for u in (os.environ.get("QM_UIN") or "").splitlines() if u.strip()]
        if keys and uins:
            if len(uins) == 1:
                log("配置", "检测到旧变量 QM_KEY/QM_UIN：{} 个 key 共用 uin={}，"
                          "请在 QQMUSIC_CK 里按 `uin#qm_keyst` 逐行写清".format(len(keys), mask(uins[0])))
                entries = [("", uins[0], k) for k in keys]
            else:
                for i, k in enumerate(keys):
                    u = uins[i] if i < len(uins) else uins[-1]
                    entries.append(("", u, k))

    accounts, seen = [], {}
    for name, uin, key in entries:
        if uin in seen:
            seen[uin] += 1
            log("配置", "uin={} 重复出现 {} 次，只保留第一条".format(mask(uin), seen[uin]))
            continue
        seen[uin] = 1
        accounts.append(Account(uin=uin, key=key, name=name, index=len(accounts) + 1))
    return accounts


def load_modules() -> dict:
    """模块开关：QQMUSIC_MODULES=`-vip_lottery,+coin_lottery_draw` 这种增量写法。

    也支持单模块 `QQMUSIC_MOD_<KEY>=0/1`（命名全大写），优先级最高。
    """
    mods = dict(DEFAULT_MODULES)
    spec = (os.environ.get("QQMUSIC_MODULES") or "").strip()
    if spec:
        for token in re.split(r"[,;\s]+", spec):
            token = token.strip()
            if not token:
                continue
            if token[0] in "+-":
                on, key = token[0] == "+", token[1:].strip().lower()
            else:
                on, key = True, token.lower()
            key = key.replace("-", "_")
            if key in mods:
                mods[key] = on
    for key in list(mods):
        env_val = os.environ.get("QQMUSIC_MOD_" + key.upper())
        if env_val is not None:
            mods[key] = env_val.strip().lower() not in ("0", "false", "no", "off", "")
    return mods


def data_dir() -> Path:
    """续期缓存目录：青龙下固定 /ql/data/qqmusic（持久卷）。"""
    raw = (os.environ.get("QQMUSIC_DATA_DIR") or "").strip()
    p = Path(raw) if raw else DEFAULT_DATA_DIR
    try:
        p.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(p, 0o700)
        except OSError:
            pass
        test = p / ".writable"
        test.write_text("ok", encoding="utf-8")
        test.unlink()
    except OSError as exc:
        fallback = SCRIPT_DIR / "data"
        fallback.mkdir(parents=True, exist_ok=True)
        print("[配置] {} 不可写（{}），改用 {}".format(p, exc, fallback), flush=True)
        return fallback
    return p


def read_json(path: Path, default=None):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def write_json(path: Path, payload) -> None:
    """原子写：先 .tmp 再 replace，避免断电/并发读到半截 JSON。"""
    path = Path(path)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
                       encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        pass


def env_bool(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() not in ("0", "false", "no", "off", "")


def env_int(name: str, default: int) -> int:
    raw = (os.environ.get(name) or "").strip()
    try:
        return int(raw)
    except (TypeError, ValueError):
        return default


def sleep(seconds: float) -> None:
    """可被 QQMUSIC_FAST=1 关掉的 sleep（测试用，生产不要开）。"""
    if env_bool("QQMUSIC_FAST"):
        return
    if seconds > 0:
        time.sleep(seconds)
