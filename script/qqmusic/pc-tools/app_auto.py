"""MuMu 模拟器里 QQ音乐的 UI 自动化（adb + uiautomator dump）。

用途：让 App 真实完成「看广告 / 听歌 / 收藏 / 分享」这类必须真人操作的任务，
再由青龙脚本（script/qqmusic）去领奖。不做任何伪造上报。

用法：
    python app_auto.py tree                  # 打印当前界面可点的节点，调试用
    python app_auto.py ads   --count 5       # 看视频广告 5 条
    python app_auto.py listen --minutes 30   # 播放音乐 30 分钟（静音）
    python app_auto.py fav                   # 收藏一首歌（并取消收藏恢复）
    python app_auto.py share                 # 分享一首歌到 QQ 好友面板后取消
    python app_auto.py daily                 # listen 30 + ads 5 + fav + share

依赖：adb 在 MuMu 安装目录 nx_main 下；设备序列号默认 127.0.0.1:16384。
"""
from __future__ import annotations

import argparse
import os
import random
import re
import subprocess
import sys
import time
import xml.etree.ElementTree as ET

ADB = os.environ.get("MUMU_ADB", r"D:\Program Files\Netease\MuMuPlayer\nx_main\adb.exe")
SERIAL = os.environ.get("MUMU_SERIAL", "127.0.0.1:16384")
PKG = "com.tencent.qqmusic"


def sh(*args, timeout=60):
    cmd = [ADB, "-s", SERIAL] + list(args)
    p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                       timeout=timeout)
    return p.stdout or ""


def log(msg):
    print("[{}] {}".format(time.strftime("%H:%M:%S"), msg), flush=True)


def ensure_connected():
    sh("connect", SERIAL)
    state = sh("get-state").strip()
    if state != "device":
        raise SystemExit("adb 未连上 {}（先在 MuMu 里启动实例 0）".format(SERIAL))


def wake():
    sh("shell", "input", "keyevent", "KEYCODE_WAKEUP")
    sh("shell", "wm", "dismiss-keyguard")


def tree():
    """返回 [(text, desc, cls, bounds, clickable)]"""
    sh("shell", "uiautomator", "dump", "/sdcard/ui.xml", timeout=90)
    raw = sh("shell", "cat", "/sdcard/ui.xml", timeout=60)
    out = []
    try:
        root = ET.fromstring(raw[raw.find("<?xml"):])
    except Exception:
        return out
    for node in root.iter("node"):
        t = (node.get("text") or "").strip()
        d = (node.get("content-desc") or "").strip()
        cls = node.get("class") or ""
        b = node.get("bounds") or ""
        m = re.match(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]", b)
        if not m:
            continue
        x1, y1, x2, y2 = map(int, m.groups())
        out.append({"text": t, "desc": d, "cls": cls, "bounds": (x1, y1, x2, y2),
                    "center": ((x1 + x2) // 2, (y1 + y2) // 2),
                    "clickable": node.get("clickable") == "true"})
    return out


def tap(x, y):
    sh("shell", "input", "tap", str(x), str(y))


def find(nodes, *keys, cls=None, exact=False):
    for n in nodes:
        blob = n["text"] + " " + n["desc"]
        for k in keys:
            hit = (blob.strip() == k) if exact else (k in blob)
            if hit and (cls is None or cls in n["cls"]):
                return n
    return None


def tap_text(*keys, wait=1.0, exact=False, cls=None):
    nodes = tree()
    n = find(nodes, *keys, exact=exact, cls=cls)
    if not n:
        return False
    tap(*n["center"])
    time.sleep(wait)
    return True


def wait_text(*keys, timeout=20, interval=1.5):
    end = time.time() + timeout
    while time.time() < end:
        if find(tree(), *keys):
            return True
        time.sleep(interval)
    return False


def launch_app():
    wake()
    cur = sh("shell", "dumpsys", "window", "|", "grep", "mCurrentFocus")
    if PKG in cur:
        return
    sh("shell", "monkey", "-p", PKG, "-c", "android.intent.category.LAUNCHER", "1")
    time.sleep(6)


def leave_ad(max_try=4):
    for _ in range(max_try):
        t = tree()
        if find(t, "点击跳转", "浏览8秒", "关闭广告") or (find(t, "广告") and not find(t, "看视频")):
            n = find(t, "关闭广告", "跳过", "×")
            if n:
                tap(*n["center"])
            else:
                sh("shell", "input", "keyevent", "KEYCODE_BACK")
            time.sleep(2)
            continue
        return True
    return False


COIN_MARKS = ("看视频", "金币收益", "赚金币", "兑换好礼")


def go_coin_page():
    """首页 -> 我的 -> 领现金 -> 金币中心。"""
    launch_app()
    leave_ad()
    close_popups()
    for _ in range(4):
        if find(tree(), *COIN_MARKS):
            return True
        # 底部「我的」tab
        if not find(tree(), "我的", exact=True):
            tap_text("我的", wait=2.2, exact=True)
        t = tree()
        n = find(t, "领现金", "领金币", "金币中心", cls=None)
        if n:
            tap(*n["center"])
            time.sleep(3.0)
            if find(tree(), *COIN_MARKS):
                return True
        # 兜底：直接点右上角领现金位置
        tap(808, 212)
        time.sleep(2.5)
        if find(tree(), *COIN_MARKS):
            return True
        time.sleep(1.0)
    return False


RISK_TEXTS = ("验证码", "安全验证", "拖动滑块", "操作频繁", "账号异常", "环境异常")


def risk_hit():
    t = tree()
    return bool(find(t, *RISK_TEXTS, exact=False))


def close_popups(max_try=3):
    """关掉签到弹窗/广告插屏。"""
    for _ in range(max_try):
        t = tree()
        n = find(t, "关闭", "跳过", "×", "我知道了", "以后再说", exact=False)
        if n:
            tap(*n["center"])
            time.sleep(1.2)
            continue
        return


def muted():
    return "1" if "mute" in sh("shell", "settings", "get", "system", "volume_music").lower() else None


def set_volume_zero():
    for s in ("music", "ring", "alarm", "notification"):
        sh("shell", "media", "volume", "--stream", "3", "--set", "0")


# ---------------------------------------------------------------- 看广告

AD_DONE_TEXTS = ("浏览时间不足", "恭喜获得", "金币已到账", "领取成功", "已获得")
AD_BAD_TEXTS = ("暂无广告", "广告加载失败", "没有更多", "已达上限")


def watch_one_ad() -> str:
    """点一次「看视频」，走完广告（点击跳转 -> 停留 8s -> 回退）。返回 ok/skip/fail。"""
    close_popups()
    if not tap_text("看视频", "看广告", wait=2.5):
        if find(tree(), *AD_BAD_TEXTS):
            return "skip"
        if not tap_text("领金币", wait=2.5):
            return "skip"
    # 广告页出现
    if not wait_text("浏览", "广告", "跳过", timeout=15):
        return "skip"
    # 按要求点「点击跳转后再浏览 8 秒」
    jumped = tap_text("点击跳转", "浏览8秒", "浏览 8 秒", wait=3)
    if not jumped:
        tap(*find(tree(), "广告").get("center", (450, 1300)))
        time.sleep(2)
    stay = 8 + random.randint(2, 4)
    log("    广告页停留 {}s".format(stay))
    time.sleep(stay)
    # 回 App
    for _ in range(2):
        sh("shell", "input", "keyevent", "KEYCODE_BACK")
        time.sleep(2)
        t = tree()
        if find(t, "看视频", "金币收益", "浏览时间不足"):
            break
    # 判定
    end = time.time() + 20
    while time.time() < end:
        t = tree()
        if find(t, *AD_DONE_TEXTS):
            time.sleep(1.5)
            close_popups(2)
            return "ok"
        if find(t, "看视频", "金币收益"):
            return "ok"
        time.sleep(2)
    close_popups(2)
    return "fail"


def cmd_ads(args):
    launch_app()
    if not go_coin_page():
        log("没找到金币中心页面，先手动打开一次再跑")
        return 1
    ok = skip = fail = 0
    for i in range(1, args.count + 1):
        r = watch_one_ad()
        log("第 {} 条广告：{}".format(i, r))
        if r == "ok":
            ok += 1
        elif r == "skip":
            skip += 1
            if skip >= 3:
                log("连续 3 次没拉到广告，停止（多为填充不足或当日次数用完）")
                break
        else:
            fail += 1
        time.sleep(random.uniform(3, 6))
    log("广告结束：成功 {} / 跳过 {} / 失败 {}".format(ok, skip, fail))
    return 0


# ---------------------------------------------------------------- 听歌

def cmd_listen(args):
    launch_app()
    set_volume_zero()
    # 首页第一条推荐直接播
    if not tap_text("推荐", "猜你喜欢", "每日推荐", wait=3):
        go_coin_page()
        tap_text("首页", wait=3)
        tap_text("推荐", "猜你喜欢", wait=3)
    nodes = tree()
    song = None
    for n in nodes:
        if n["clickable"] and n["bounds"][3] - n["bounds"][1] > 80 and n["bounds"][0] < 600:
            song = n
            break
    if song:
        tap(*song["center"])
        time.sleep(4)
    # 兜底：底部播放条里的播放入口
    if not find(tree(), "暂停", "正在播放"):
        tap_text("播放", wait=3)
    log("开始播放，静音，计时 {} 分钟".format(args.minutes))
    total = args.minutes * 60
    step = 300
    for _ in range(0, total, step):
        time.sleep(min(step, total))
        # 防止息屏/被广告打断：把音量压到 0 并确认还在播
        set_volume_zero()
        if not find(tree(), "暂停"):
            tap_text("播放", wait=2)
    log("听歌结束")
    return 0


# ---------------------------------------------------------------- 收藏 / 分享

def open_first_song_menu():
    launch_app()
    tap_text("首页", wait=2)
    tap_text("推荐", "猜你喜欢", wait=3)
    time.sleep(2)
    nodes = tree()
    # 找歌曲条目（高度适中的可点节点），长按弹菜单
    for n in nodes:
        x1, y1, x2, y2 = n["bounds"]
        if n["clickable"] and 90 < (y2 - y1) < 220 and x1 < 200:
            sh("shell", "input", "swipe", str(n["center"][0]), str(n["center"][1]),
               str(n["center"][0]), str(n["center"][1]), "900")
            time.sleep(2)
            return True
    return False


def cmd_fav(args):
    if not open_first_song_menu():
        log("没定位到歌曲条目（界面变了），跳过")
        return 1
    on = find(tree(), "已收藏", "取消收藏")
    if on:
        tap(*on["center"])
        log("原本已收藏 -> 取消（保持原状）")
        time.sleep(1.5)
        tap(*find(tree(), "已收藏", "取消收藏")["center"]) if find(tree(), "已收藏", "取消收藏") else None
        return 0
    n = find(tree(), "收藏")
    if not n:
        log("菜单里没有收藏项，关闭菜单")
        sh("shell", "input", "keyevent", "KEYCODE_BACK")
        return 1
    tap(*n["center"])
    time.sleep(2)
    log("已收藏（任务计数）")
    sh("shell", "input", "keyevent", "KEYCODE_BACK")
    # 恢复：再点一次取消收藏
    time.sleep(1)
    if open_first_song_menu():
        n2 = find(tree(), "已收藏", "取消收藏")
        if n2:
            tap(*n2["center"])
            log("已取消收藏（恢复原状）")
        sh("shell", "input", "keyevent", "KEYCODE_BACK")
    return 0


def cmd_share(args):
    if not open_first_song_menu():
        log("没定位到歌曲条目，跳过")
        return 1
    n = find(tree(), "分享")
    if not n:
        log("菜单里没有分享项")
        sh("shell", "input", "keyevent", "KEYCODE_BACK")
        return 1
    tap(*n["center"])
    time.sleep(3)
    # 到分享面板即算完成，直接退回来（不真的发给别人）
    log("已打开分享面板（任务计数），关闭")
    for _ in range(3):
        sh("shell", "input", "keyevent", "KEYCODE_BACK")
        time.sleep(1)
    return 0



# ---------------------------------------------------------------- 金币中心广告连点

def coin_value(nodes):
    for n in nodes:
        t = n["text"] + n["desc"]
        m = re.search(r"金币收益[:：]\s*(\d+)", t)
        if m:
            return int(m.group(1))
    return None


def open_coin_center():
    """我的 -> 领现金/金币 -> 金币中心页"""
    launch_app()
    leave_ad()
    for _ in range(3):
        t = tree()
        if coin_value(t) is not None:
            return True
        if tap_text("我的", wait=3):
            t = tree()
            n = find(t, "领现金", "金币", "金币中心")
            if n:
                tap(*n["center"])
                time.sleep(5)
                continue
        time.sleep(1)
    return coin_value(tree()) is not None


def tap_watch_button():
    t = tree()
    anchor = find(t, "看视频领金币", "看视频得金币", "看视频")
    if anchor:
        x1, y1, x2, y2 = anchor["bounds"]
        # 按钮在该行右侧
        tap(x2 - 60, (y1 + y2) // 2)
        return True
    if find(t, "已达上限", "今日次数已用完", "暂无广告"):
        return False
    tap(744, 1300)  # 兜底坐标
    return True


def cmd_coin_ads(args):
    """在金币中心循环「看视频 -> 浏览5秒翻倍」，靠金币余额变化判成败。"""
    if not open_coin_center():
        log("没进入金币中心，退出（常见原因：被「领0.3元提现卡/去下载」浮层挡住，需人工关一次）")
        return 1
    start = coin_value(tree())
    log("起始金币 {}".format(start))
    ok = fail = 0
    for i in range(1, args.count + 1):
        if risk_hit():
            log("检测到风控/验证提示，立即停止")
            return 2
        before = coin_value(tree())
        if not tap_watch_button():
            log("没有可看的广告了")
            break
        time.sleep(4)
        # 奖励弹窗里的「浏览X秒再领N金币」
        got = tap_text("浏览5秒再领", "浏览 5 秒再领", "再领", wait=1.5)
        if not got:
            # 弹窗按钮位置固定（900x1600 下 x=450,y=830），webview 文本偶尔不暴露
            tap(450, 830)
            time.sleep(2)
        if True:
            time.sleep(7)
            sh("shell", "input", "keyevent", "KEYCODE_BACK")
            time.sleep(2.5)
            # 关掉落地页残留
            t = tree()
            n = find(t, "关闭", "×", "关闭广告")
            if n and coin_value(t) is None:
                tap(*n["center"])
                time.sleep(1.5)
        else:
            log("  没找到翻倍按钮（可能是纯发放弹窗）")
        after = coin_value(tree())
        gained = (after - before) if (after is not None and before is not None) else None
        log("第 {} 轮：金币 {} -> {}（+{}）".format(i, before, after, gained))
        if gained and gained > 0:
            ok += 1
        else:
            fail += 1
            if fail >= 2:
                log("连续没涨金币，停止")
                break
        # 弹窗关闭
        t = tree()
        n = find(t, "关闭", "×", "我知道了")
        if n and coin_value(t) is None:
            tap(*n["center"])
            time.sleep(1.2)
        time.sleep(random.uniform(2, 4))
    end = coin_value(tree())
    log("结束金币 {}，本次共 +{}，成功 {} 轮".format(end, (end - start) if (end and start) else None, ok))
    return 0


def cmd_daily(args):
    rc = cmd_listen(args)
    close_popups(3)
    cmd_fav(args)
    close_popups(3)
    cmd_share(args)
    close_popups(3)
    cmd_ads(args)
    return rc


def main():
    ap = argparse.ArgumentParser(description="MuMu 里 QQ音乐真实行为自动化")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("tree")
    p = sub.add_parser("ads"); p.add_argument("--count", type=int, default=5); p.set_defaults(fn=cmd_ads)
    p = sub.add_parser("listen"); p.add_argument("--minutes", type=int, default=30); p.set_defaults(fn=cmd_listen)
    p = sub.add_parser("fav"); p.set_defaults(fn=cmd_fav)
    p = sub.add_parser("share"); p.set_defaults(fn=cmd_share)
    p = sub.add_parser("coinads"); p.add_argument("--count", type=int, default=10); p.set_defaults(fn=cmd_coin_ads)
    p = sub.add_parser("daily"); p.add_argument("--count", type=int, default=5)
    p.add_argument("--minutes", type=int, default=30); p.set_defaults(fn=cmd_daily)
    args = ap.parse_args()

    ensure_connected()
    if args.cmd == "tree":
        for n in tree():
            if n["text"] or n["desc"]:
                print("{:<28} {:<28} {}".format(n["text"][:26], n["desc"][:26], n["bounds"]))
        return 0
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
