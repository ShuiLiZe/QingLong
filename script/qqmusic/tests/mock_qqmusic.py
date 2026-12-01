#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""QQ音乐接口 mock 服务（仅本地测试用，不联网）。

模拟 u6 musics.fcg（h5 签名通道）与 u.y.qq.com musicu.fcg（小程序/App 通道），
用一份内存状态模拟「今天没签 → 签完再跑就是已签」的幂等行为，用来在没真凭证时
把 qqmusic_checkin.py 的全链路（多账号、模块隔离、code 2000、脱敏）跑一遍。

启动
    python tests/mock_qqmusic.py 8899
    QQMUSIC_API_SIGNED=http://127.0.0.1:8899/cgi-bin/musics.fcg \
    QQMUSIC_API_MINA=http://127.0.0.1:8899/cgi-bin/musicu.fcg \
    QQMUSIC_CK='123456789#Q_H_L_MOCKKEY0000' QQMUSIC_FAST=1 \
    python qqmusic_checkin.py --debug

行为开关
    MOCK_KEYS   合法 key 列表（逗号分隔），默认 "Q_H_L_MOCKKEY0000"
    MOCK_EXPIRE 设为 1 则所有请求返回 code 2000（测凭证失效路径）
"""

from __future__ import annotations

import json
import os
import sys
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

VALID_KEYS = [k.strip() for k in (os.environ.get("MOCK_KEYS") or "Q_H_L_MOCKKEY0000").split(",")
              if k.strip()]
EXPIRE = os.environ.get("MOCK_EXPIRE") == "1"
NICKS = {"123456789": "测试小号", "987654321": "第二个号"}

STATE: dict = {}


def st(uin: str) -> dict:
    if uin not in STATE:
        STATE[uin] = {
            "task_sign": False,
            "vip_signed": False,
            "coupon_claimed": False,
            "incentive_claimed": False,
            "milestone_claimed": False,
            "gift_claimed": False,
            "lottery_left": 2,
            "coin_signed": False,
            "coin_task_claimed": False,
            "lottery_sign": False,
            "daily_claimed": False,
            "coin_draw_left": 2,
            "score": 120,
            "coins": 500,
            "calls": [],
        }
    return STATE[uin]


def ok(data, code=0):
    return {"code": code, "data": data}


def dispatch(uin: str, module: str, method: str, param: dict) -> dict:
    s = st(uin)
    s["calls"].append((module, method))
    month = param.get("month") or ""

    # --- 任务中心签到 ---------------------------------------------------
    if module == "music.lvz.MuFest13TaskSvr":
        if param.get("Cmd") == "qry":
            return ok({"Ret": 20019 if s["task_sign"] else 0, "Total": s["score"]})
        s["task_sign"] = True
        s["score"] += 5
        return ok({"Ret": 0, "Total": s["score"]})

    # --- 会员福利站签到 -------------------------------------------------
    if module == "music.vipcgi.RenewalPlaySignInCgi":
        if method == "GetMonthSignInData":
            days = [{"day": d, "signInStatus": 2 if (s["vip_signed"] and d <= 3) else 0}
                    for d in range(1, 31)]
            return ok({"days": days, "monthly": {"signedDays": 3 if s["vip_signed"] else 2}})
        if method == "RenewalPlaySignIn":
            if s["vip_signed"]:
                return ok({"retCode": 14822150})
            s["vip_signed"] = True
            return ok({"retCode": 0, "todayIncentive": {"incentiveName": "3 天绿钻体验卡"}})
        if method == "GetMonthSignInMilestoneIncentive":
            return ok({"milestoneIncentive": [
                {"signInDay": 28, "status": 2 if s["milestone_claimed"] else 1,
                 "name": "满 28 天礼包"}]})
        if method == "ClaimMilestoneIncentive":
            if s["milestone_claimed"]:
                return ok({"retCode": 14816772})
            s["milestone_claimed"] = True
            return ok({"retCode": 0})
        return ok({"retCode": 0})

    # --- 星愿 -----------------------------------------------------------
    if module == "music.vipcgi.StarWishTaskCgi":
        return ok({"seasonID": "S2026M12", "tasks": [
            {"taskType": 502, "name": "听歌领券"},
            {"taskType": 1, "name": "普通任务"}]})
    if module == "music.vipcgi.StarWishLotteryCgi":
        if method == "GetIncentives":
            return ok({"incentives": [
                {"id": 1, "status": 2 if s["incentive_claimed"] else 1, "name": "旅程一档"}]})
        if method == "ClaimIncentives":
            if s["incentive_claimed"]:
                return ok({"retCode": 100004})
            s["incentive_claimed"] = True
            return ok({"retCode": 0})
    if module == "music.vipcgi.VipRenewalCouponCgi":
        if method == "QueryVipRenewCouponInfo":
            return ok({"couponList": [
                {"couponID": "CP001", "couponName": "星愿礼券 5 元",
                 "status": 2 if s["coupon_claimed"] else 1}]})
        if method == "ClaimVipRenewCoupon":
            if s["coupon_claimed"]:
                return ok({"retCode": 14816772})
            s["coupon_claimed"] = True
            return ok({"retCode": 0})
    if module == "music.vipcgi.VipRenewalMonthGiftCgi":
        if method == "QueryVipRenewalMonthlyGiftPool":
            return ok({"giftPoolType": 2, "poolStatus": 3,
                       "gift": {"name": "月度好礼·会员卡", "availableStock": 0 if s["gift_claimed"] else 5}})
        s["gift_claimed"] = True
        return ok({"retCode": 0, "gift": {"name": "月度好礼·会员卡"}})
    if module == "music.vipcgi.VipRenewalLotteryCgi":
        if method == "QueryVipRenewDrawInfo":
            return ok({"lotteryCount": s["lottery_left"]})
        s["lottery_left"] -= 1
        return ok({"retCode": 0, "prize": {"prizeName": "绿钻 1 天"}})

    # --- 金币中心签到（mina / app 共用一套 module 名） -------------------
    if module == "music.actCenter.ActCenterSignNewSvr":
        act = param.get("ActID")
        if act == "Z156KEu":                     # 金币抽奖活动签到
            if method == "GetSignInSummary":
                return ok({"retCode": 0, "Info": {"IsSignIn": s["lottery_sign"]}})
            if method == "GetSignInTaskList":
                return ok({"retCode": 0, "Info": {"IsSignIn": s["lottery_sign"]},
                           "TaskListInfo": {"TaskList": {"ContinueTaskList": {}}}})
            if method == "SignIn":
                s["lottery_sign"] = True
                return ok({"retCode": 0, "Info": {"IsSignIn": True}})
        if method == "GetSignInSummary":
            return ok({"retCode": 0, "CoinNum": s["coins"], "Info": {"IsSignIn": s["coin_signed"]}})
        if method == "GetSignInTaskList":
            tasks = {"T1": {"ID": "T1", "Name": "签到领 20 金币",
                            "State": 0 if s["coin_task_claimed"] else (2 if s["coin_signed"] else 1),
                            "PrizeList": [{"Type": 12, "Value": 20, "Name": "20 金币"}]}}
            return ok({"retCode": 0, "Info": {"IsSignIn": s["coin_signed"]},
                       "TaskListInfo": {"TaskList": {"ContinueTaskList": tasks}}})
        if method == "SignIn":
            s["coin_signed"] = True
            return ok({"retCode": 0, "Info": {"IsSignIn": True}})
        if method == "AwardPrize":
            if s["coin_task_claimed"]:
                return ok({"retCode": 100004})
            s["coin_task_claimed"] = True
            return ok({"retCode": 0, "awardValue": 20})

    # --- 每日任务楼层 ---------------------------------------------------
    if module == "music.activeCenter.FloorManagerSvr":
        conf = {"ActID": "Z1NRf2o", "ActTaskModule": {"TaskList": [
            {"ID": "D1", "Name": "听 3 首歌", "State": 3 if s["daily_claimed"] else 2,
             "Type": 1, "TaskMaxTimes": 1, "PrizeList": [{"Type": 12, "Value": 30, "Name": "30 金币"}]},
            {"ID": "D2", "Name": "定时领金币", "State": 2, "Type": 600,
             "PrizeList": [{"Type": 12, "Value": 10, "Name": "10 金币"}]},
            {"ID": "D3", "Name": "还没做完", "State": 1, "Type": 1,
             "PrizeList": [{"Type": 12, "Value": 5, "Name": "5 金币"}]},
        ]}}
        return ok({"Floors": [{"ItemList": [{"ResourceConf": json.dumps(conf, ensure_ascii=False)}]}]})

    # --- 每日任务领奖 ---------------------------------------------------
    if module == "music.activeCenter.ActTaskNewSvr":
        if s["daily_claimed"]:
            return ok({"retCode": 100004})
        s["daily_claimed"] = True
        return ok({"retCode": 0, "awardValue": 30})

    # --- 金币抽奖 -------------------------------------------------------
    if module == "music.actCenter.CoinLotterySvr":
        if method == "GetCoinUserInfo":
            return ok({"lotteryRemain": s["coin_draw_left"], "coinNum": s["coins"]})
        s["coin_draw_left"] -= 1
        return ok({"retCode": 0, "lotteryGift": json.dumps(
            {"giftName": "金币", "awardValue": 15}, ensure_ascii=False)})

    # --- 用户信息 -------------------------------------------------------
    if module == "music.UserInfo.userInfoServer":
        return ok({"info": {"nick": NICKS.get(uin, "账号" + uin[-3:])}})

    return ok({"retCode": 0, "note": "mock 未实现 {}/{}".format(module, method)})


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *a):                  # 静音访问日志
        pass

    def _send(self, payload: dict, status: int = 200):
        body = json.dumps(payload, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length).decode("utf-8", "replace")
        parsed_url = urllib.parse.urlparse(self.path)
        query = urllib.parse.parse_qs(parsed_url.query)

        # 续期：URL 带 data=，body 为空
        if "data" in query and not raw.strip():
            return self._handle_refresh(query)

        try:
            body = json.loads(raw)
        except ValueError:
            return self._send({"code": 500, "error": "bad json"})

        comm = body.get("comm") or {}
        uin = str(comm.get("uin") or "")
        key = comm.get("authst") or ""
        if not key:                                   # h5 通道凭证在 Cookie 里
            cookie = self.headers.get("Cookie") or ""
            for part in cookie.split(";"):
                if part.strip().startswith("qm_keyst="):
                    key = part.strip().split("=", 1)[1]
        renewed = str(key).startswith("Q_H_L_RENEWED")
        if EXPIRE or (key not in VALID_KEYS and not renewed):
            return self._send({"code": 2000, "error": "login expired"})
        if not uin:
            return self._send({"code": 2001, "error": "no uin"})

        out = {"code": 0}
        for req_key, node in body.items():
            if req_key == "comm" or not isinstance(node, dict):
                continue
            res = dispatch(uin, node.get("module", ""), node.get("method", ""),
                           node.get("param") or {})
            out[req_key] = {"code": res.get("code", 0), "data": res.get("data")}
        return self._send(out)

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        query = urllib.parse.parse_qs(parsed.query)
        if "data" in query:                          # 续期走 GET + data 参数
            return self._handle_refresh(query)
        if self.path.startswith("/state"):
            return self._send(STATE)
        if self.path.startswith("/reset"):
            STATE.clear()
            return self._send({"ok": True})
        return self._send({"code": 404}, 404)

    def _handle_refresh(self, query):
        try:
            body = json.loads(urllib.parse.unquote(query["data"][0]))
        except ValueError:
            return self._send({"code": 500, "error": "bad data param"})
        if EXPIRE:
            return self._send({"code": 2000, "error": "mock expired"})
        req = body.get("req_1") or body.get("req_0") or {}
        param = req.get("param") or {}
        return self._send({"code": 0, "req1": {"code": 0, "data": {
            "musickey": "Q_H_L_RENEWED" + str(param.get("musicid"))[-4:],
            "openid": "mockopenid", "access_token": "mocktoken"}}})


def main() -> int:
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8899
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print("mock qqmusic listening on http://127.0.0.1:{}".format(port), flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
