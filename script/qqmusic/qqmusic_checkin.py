#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
new Env('QQ音乐签到');
cron: 5 8 * * *
"""

# QQ音乐 · 每日签到 + 做任务（青龙脚本）
#
# 环境变量
#   QQMUSIC_CK        必填。多账号换行，每行 `uin#qm_keyst`，可写成 `备注#uin#qm_keyst`。
#                     兼容旧变量 QM_KEY（多行 key）+ QM_UIN（单行 uin，仅单账号可靠）。
#   QQMUSIC_MODULES   选填。增量开关，如 `-vip_lottery,+coin_lottery_draw`。
#   QQMUSIC_MOD_XXX   选填。单模块开关键，如 QQMUSIC_MOD_COIN_LOTTERY_DRAW=1。
#   QQMUSIC_DATA_DIR  选填。续期缓存目录，默认 /ql/data/qqmusic（青龙持久卷）。
#   QQMUSIC_PUSH      选填。0 关闭推送，只打日志。
#   QQMUSIC_PUSH_ALWAYS 选填。0 表示「全都没变化就不推送」，默认 1 每天推一条。
#
# 用法
#   python3 qqmusic_checkin.py            # 正常跑（签到 + 做任务 + 推送）
#   python3 qqmusic_checkin.py --check    # 只读体检：不签到、不领取、不推送
#   python3 qqmusic_checkin.py --debug    # 额外打印每个接口的脱敏回包
#   python3 qqmusic_checkin.py --only vip_sign,coin_sign   # 只跑指定模块
#   python3 qqmusic_checkin.py --fresh     # 忽略本地缓存里的旧 key，强制用环境变量的
#
# 凭证失效时脚本会把「需要重新抓 qm_keyst」写进日志和推送，不会自动做任何登录动作。
# 说明文档见同目录 README.md；细节注释都在 qm_base/qm_client/qm_tasks 里。

from __future__ import annotations

import argparse
import os
import sys
import traceback
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from qm_base import (  # noqa: E402
    Logger,
    MODULE_LABELS,
    Result,
    clean_nick,
    data_dir,
    load_accounts,
    load_modules,
    mask,
    now_cn,
    read_json,
    write_json,
)
from qm_client import LoginExpired, QMClient, QMError  # noqa: E402
from qm_app import AppTasks  # noqa: E402
from qm_tasks import Tasks  # noqa: E402

# 执行顺序：签到在前，领奖在后（有的奖励要求当天已签）
MODULE_ORDER = [
    "app_task_claim",
    "app_task_report",
    "app_ad_task",
    "task_center_sign",
    "vip_sign",
    "coin_sign",
    "coin_lottery_sign",
    "coupon",
    "incentives",
    "month_milestone",
    "monthly_gift",
    "vip_lottery",
    "daily_task_claim",
    "coin_lottery_draw",
]


# --------------------------------------------------------------------------
# 单账号执行
# --------------------------------------------------------------------------

def run_account(account, modules, args, log) -> dict:
    """跑一个账号，返回 {ok, name, lines, gained, coins, expired}。"""
    state = {"ok": True, "name": account.display, "lines": [], "gained": 0,
             "coins": 0, "expired": False, "results": []}
    client = QMClient(account, data_dir(), log=log, debug=args.debug, fresh=args.fresh)

    # 1) 探活：先判凭证还能不能用，别把一堆模块全跑成 2000
    try:
        info = client.profile(live=True)
    except LoginExpired:
        log("账号", "{} 凭证已过期，尝试用旧 key 续期".format(account.display))
        try:
            renewed = client.refresh()
        except Exception as exc:                    # noqa: BLE001 续期失败不算异常流程
            log("续期", "{} 续期异常：{}".format(account.display, str(exc)[:80]))
            renewed = False
        if renewed:
            try:
                info = client.profile(live=True)
            except LoginExpired:
                info = {}
        else:
            info = {}
        if not info:
            state["ok"] = False
            state["expired"] = True
            state["lines"].append("❌ 凭证失效：qm_keyst 已过期且无法续期，需要重新抓取")
            log("账号", "{} 凭证失效：qm_keyst 已过期且无法续期".format(account.display))
            return state
    except QMError as exc:
        state["ok"] = False
        state["lines"].append("❌ 凭证校验失败：{}".format(str(exc)[:80]))
        return state

    nick = clean_nick(info.get("nick"))
    if nick:
        account.nick = nick
        state["name"] = account.display
    log("账号", "{}（uin={}）登录态正常{}".format(
        state["name"], mask(account.uin), "，昵称 " + nick if nick else ""))

    # 2) 逐模块执行，单项隔离
    box = Tasks(client, log)
    abox = AppTasks(client, log)
    for key in MODULE_ORDER:
        if not modules.get(key):
            if args.debug:
                log("跳过", "{} 已关闭".format(MODULE_LABELS[key]))
            continue
        fn = getattr(box, key, None) or getattr(abox, key, None)
        if not fn:
            continue
        try:
            res = fn(check_only=args.check)
        except LoginExpired:
            state["ok"] = False
            state["expired"] = True
            state["lines"].append("❌ {}：登录态中途失效（需要重新抓 qm_keyst）".format(
                MODULE_LABELS[key]))
            break
        except QMError as exc:
            state["ok"] = False
            res = Result(key, MODULE_LABELS[key], False, "接口失败：{}".format(str(exc)[:80]))
        except Exception as exc:                    # noqa: BLE001 任何模块炸了都不影响别的
            state["ok"] = False
            res = Result(key, MODULE_LABELS[key], False, "异常：{}".format(str(exc)[:80]))
            if args.debug:
                log("异常", traceback.format_exc(limit=3))
        state["results"].append(res)
        state["gained"] += res.gained
        state["coins"] += res.coins
        icon = "✅" if res.ok else "❌"
        if res.skipped and res.ok:
            icon = "➖"
        log(MODULE_LABELS[key], "{} {}".format(icon, res.detail))
        state["lines"].append("{} {}：{}".format(icon, res.name, res.detail))

    # 3) 跑完再续一次，尽量把 72h 窗口往后推
    try:
        client.refresh()
    except Exception:                                # noqa: BLE001 续期失败无所谓
        pass
    return state


# --------------------------------------------------------------------------
# 汇总 / 推送
# --------------------------------------------------------------------------

def build_summary(states, args, modules) -> tuple:
    ok_cnt = len([s for s in states if s["ok"]])
    fail_cnt = len(states) - ok_cnt
    head = "【QQ音乐{}】{} 个账号 · 成功 {} / 失败 {}".format(
        "体检" if args.check else "签到", len(states), ok_cnt, fail_cnt)
    total_gain = sum(s["gained"] for s in states)
    total_coin = sum(s["coins"] for s in states)
    if total_gain or total_coin:
        head += " · 成长值 +{} · 金币 +{}".format(total_gain, total_coin)

    body = [head]
    for st in states:
        body.append("")
        body.append("👤 {}".format(st["name"]))
        body.extend(st["lines"] or ["（无输出）"])
        if st.get("expired"):
            body.append("   ↳ 重新抓法：QQ音乐 PC 端登录 → 抓包取 qm_keyst → 更新 QQMUSIC_CK")
    if args.check:
        body.append("")
        body.append("（--check 只读体检，未做任何签到/领取）")
    changed = any(not r.skipped for st in states for r in st["results"])
    return "\n".join(body), changed, fail_cnt


def push(title: str, content: str, log) -> None:
    """推送分层：青龙自带 notify → 老 sendNotify → 仓库 notification → 只打日志。"""
    try:
        from notify import send as ql_send          # 青龙自带，最优先
    except Exception:                               # noqa: BLE001
        ql_send = None
    if ql_send:
        try:
            ql_send(title, content)
            log("推送", "已通过青龙 notify 发送")
            return
        except Exception as exc:                    # noqa: BLE001
            log("推送", "青龙 notify 失败：{}".format(str(exc)[:80]))

    try:
        from sendNotify import send as old_send     # 老版青龙
    except Exception:                               # noqa: BLE001
        old_send = None
    if old_send:
        try:
            old_send(title, content)
            log("推送", "已通过 sendNotify 发送")
            return
        except Exception as exc:                    # noqa: BLE001
            log("推送", "sendNotify 失败：{}".format(str(exc)[:80]))

    try:
        sys.path.insert(0, str(SCRIPT_DIR.parent.parent))
        from notification import send_notification, NotificationLevel  # 仓库内通用推送
        send_notification(title, content, level=NotificationLevel.TIME_SENSITIVE)
        log("推送", "已通过仓库 notification 模块发送")
        return
    except Exception as exc:                        # noqa: BLE001
        log("推送", "未配置推送通道（{}），结果只写日志".format(str(exc)[:60]))


# --------------------------------------------------------------------------
# main
# --------------------------------------------------------------------------

def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="QQ音乐每日签到 + 做任务")
    parser.add_argument("--check", action="store_true", help="只读体检，不签到不领取不推送")
    parser.add_argument("--debug", action="store_true", help="打印脱敏后的接口回包")
    parser.add_argument("--quiet", action="store_true", help="只输出汇总，不打明细")
    parser.add_argument("--fresh", action="store_true", help="忽略本地缓存 key")
    parser.add_argument("--only", default="", help="只跑指定模块，逗号分隔")
    parser.add_argument("--no-push", action="store_true", help="本次不推送")
    args = parser.parse_args(argv)

    for stream in (sys.stdout, sys.stderr):          # Windows 本地跑别乱码；青龙里 utf-8 本来就是对的
        try:
            stream.reconfigure(encoding="utf-8")
        except Exception:                            # noqa: BLE001
            pass

    log = Logger(data_dir() / "run.log", debug=args.debug)
    stamp = now_cn().strftime("%Y-%m-%d %H:%M:%S")
    log("启动", "{} · 模式：{}{}".format(stamp, "只读体检" if args.check else "签到",
                                        " · DEBUG" if args.debug else ""))

    accounts = load_accounts(log)
    if not accounts:
        msg = "未配置 QQMUSIC_CK（格式 `uin#qm_keyst`，多账号换行）"
        log("配置", msg)
        if not args.check and not args.no_push and \
                str(os.environ.get("QQMUSIC_PUSH", "1")).strip() != "0":
            push("【QQ音乐】未配置凭证", msg + "\n\n" + stamp, log)
        return 1
    log("配置", "读到 {} 个账号：{}".format(
        len(accounts), "、".join(mask(a.uin) for a in accounts)))

    modules = load_modules()
    if args.only:
        wanted = {t.strip().lower().replace("-", "_") for t in args.only.split(",") if t.strip()}
        unknown = wanted - set(modules)
        if unknown:
            log("配置", "忽略未知模块：{}".format("、".join(sorted(unknown))))
        for key in modules:
            modules[key] = key in wanted

    enabled = [MODULE_LABELS[k] for k, v in modules.items() if v]
    log("配置", "启用模块 {} 个：{}".format(len(enabled), "、".join(enabled)))

    states = []
    for account in accounts:
        log("账号", "===== 开始处理 {} =====".format(account.display))
        try:
            states.append(run_account(account, modules, args, log))
        except Exception as exc:                    # noqa: BLE001 单账号整体异常不影响别人
            log("异常", "{} 执行失败：{}".format(account.display, str(exc)[:100]))
            if args.debug:
                log("异常", traceback.format_exc(limit=4))
            states.append({"ok": False, "name": account.display,
                           "lines": ["❌ 执行异常：{}".format(str(exc)[:100])],
                           "gained": 0, "coins": 0, "expired": False, "results": []})

    summary, changed, fail_cnt = build_summary(states, args, modules)
    state_file = data_dir() / "state.json"
    prev = read_json(state_file, {}) or {}
    write_json(state_file, {
        "last_run": stamp,
        "date": now_cn().strftime("%Y-%m-%d"),
        "mode": "check" if args.check else "sign",
        "runs": int(prev.get("runs") or 0) + 1,
        "accounts": [{"uin": mask(a.uin), "name": s["name"], "ok": s["ok"]} for a, s in
                     zip(accounts, states)],
    })

    if not args.quiet:
        print("")
        print(summary)
    else:
        print(summary.splitlines()[0])

    # QQMUSIC_PUSH=0 或 --no-push：只打日志不推送
    push_off = args.no_push or str(os.environ.get("QQMUSIC_PUSH", "1")).strip() == "0"
    push_always = (not args.check) and (not push_off)
    if push_always and (changed or fail_cnt or
                        str(os.environ.get("QQMUSIC_PUSH_ALWAYS", "1")).strip() != "0"):
        push("【QQ音乐】{} · {}/{} 成功".format(
            "体检" if args.check else "签到", len(states) - fail_cnt, len(states)), summary, log)

    expired = [s["name"] for s in states if s.get("expired")]
    if expired:
        log("提醒", "以下账号凭证失效，需要重新抓 qm_keyst：{}".format("、".join(expired)))
        return 2
    return 0 if fail_cnt == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
