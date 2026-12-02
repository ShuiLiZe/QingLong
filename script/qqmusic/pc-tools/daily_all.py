"""每天一次的 App 端任务自动化（本机 Windows）。

做的事（全部是真实操作，不做任何伪造上报）：
  1. 确保 MuMu 实例在跑、adb 连上、QQ音乐在前台
  2. 金币中心「看视频」连点 N 轮（每轮 +45 基础 + 浏览5秒翻倍）
  3. 静音播放 M 分钟，把「听歌得金币」时段任务跑到 State=2
  4. 收藏一首歌 -> 取消收藏（恢复原状）
  5. 打开分享面板后返回（不真的发给别人）
  6. 调用脚本侧的领奖模块，把 App 端已完成的奖励领掉

用法：
    python daily_all.py                # 默认：广告 8 轮、听歌 30 分钟
    python daily_all.py --ads 3 --listen 5
    python daily_all.py --no-claim     # 只做行为，不领奖
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
MUMU = Path(r"D:\Program Files\Netease\MuMuPlayer")
MANAGER = MUMU / "nx_main" / "MuMuManager.exe"
ADB = MUMU / "nx_main" / "adb.exe"
SERIAL = "127.0.0.1:16384"
CK_FILE = Path(r"D:\workspaces\qqmusic_ck.txt")
QL_SCRIPT = Path(r"D:\workspaces\_ql\script\qqmusic\qqmusic_checkin.py")
LOG_DIR = HERE / "logs"

sys.path.insert(0, str(HERE))


def log(msg):
    line = "[{}] {}".format(time.strftime("%Y-%m-%d %H:%M:%S"), msg)
    print(line, flush=True)
    LOG_DIR.mkdir(exist_ok=True)
    with open(LOG_DIR / "daily-{}.log".format(time.strftime("%Y%m%d")), "a", encoding="utf-8") as f:
        f.write(line + "\n")


def adb(*args, timeout=120):
    p = subprocess.run([str(ADB), "-s", SERIAL] + list(args), capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=timeout)
    return (p.stdout or "").strip()


def ensure_emulator() -> bool:
    try:
        out = subprocess.run([str(MANAGER), "info", "-v", "0"], capture_output=True, text=True,
                             encoding="utf-8", errors="replace", timeout=60).stdout or ""
    except Exception as e:
        log("MuMuManager 调用失败: {}".format(e))
        return False
    if '"player_state":"started"' in out.replace(" ", "") or "started" in out:
        log("模拟器已在运行")
    else:
        log("启动模拟器实例 0")
        subprocess.run([str(MANAGER), "control", "-v", "0", "launch"], capture_output=True, timeout=120)
        time.sleep(35)
    for _ in range(10):
        adb("connect", SERIAL)
        if adb("get-state") == "device":
            log("adb 已连接")
            return True
        time.sleep(5)
    log("adb 连不上")
    return False


def ensure_proxy(on=True):
    if on:
        adb("shell", "settings", "put", "global", "http_proxy", "127.0.0.1:8081")
    else:
        adb("shell", "settings", "put", "global", "http_proxy", ":0")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ads", type=int, default=8, help="看视频广告轮数")
    ap.add_argument("--listen", type=int, default=30, help="听歌分钟数")
    ap.add_argument("--no-fav", action="store_true")
    ap.add_argument("--no-share", action="store_true")
    ap.add_argument("--no-claim", action="store_true")
    args = ap.parse_args()

    log("=== 开始 ===")
    if not ensure_emulator():
        log("模拟器不可用，退出")
        return 2
    adb("shell", "svc", "power", "stayon", "true")

    import app_auto as A

    rc = 0
    if args.ads > 0:
        log("--- 看广告 {} 轮 ---".format(args.ads))
        try:
            A.cmd_coin_ads(argparse.Namespace(count=args.ads))
        except Exception as e:
            log("广告步骤异常: {}".format(e))
            rc = 1
    if args.listen > 0:
        log("--- 听歌 {} 分钟 ---".format(args.listen))
        try:
            A.cmd_listen(argparse.Namespace(minutes=args.listen))
        except Exception as e:
            log("听歌步骤异常: {}".format(e))
            rc = 1
    if not args.no_fav:
        log("--- 收藏/取消收藏 ---")
        try:
            A.cmd_fav(argparse.Namespace())
        except Exception as e:
            log("收藏步骤异常: {}".format(e))
    if not args.no_share:
        log("--- 分享面板 ---")
        try:
            A.cmd_share(argparse.Namespace())
        except Exception as e:
            log("分享步骤异常: {}".format(e))

    if not args.no_claim:
        log("--- 领取 App 端已完成奖励 ---")
        ck = CK_FILE.read_text(encoding="utf-8").strip() if CK_FILE.exists() else ""
        if not ck:
            log("没有凭证文件，跳过领奖")
        else:
            env = dict(os.environ, QQMUSIC_CK=ck, QQMUSIC_PUSH="0")
            p = subprocess.run([sys.executable, str(QL_SCRIPT), "--only", "app_task_claim",
                                "--debug" if "--debug" in sys.argv else "--quiet"],
                               capture_output=True, text=True, encoding="utf-8", errors="replace",
                               env=env, cwd=str(QL_SCRIPT.parent), timeout=900)
            for line in (p.stdout or "").splitlines():
                if line.strip():
                    log("  " + line.rstrip())

    log("=== 结束 rc={} ===".format(rc))
    return rc


if __name__ == "__main__":
    sys.exit(main())
