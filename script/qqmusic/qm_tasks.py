#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""QQ音乐签到脚本 · 业务层（11 个模块，一个模块一个方法）。

本文件被 qqmusic_checkin.py 导入，**不要**在头部写 cron 注释（AutoAddCron 会多建任务）。

接口来源
  * 会员福利站那一套（vipcgi / lvz / StarWish）来自底稿 cbywyz/ha-qqmusic-checkin 的
    qqmusic_checkin.py，已在线上长期验证。
  * 金币中心 / 活动中心那几条来自 MaYIHEI/paperclip 的 qqmusic.js（Loon 写法），
    这里只移植「读状态 + 领已完成任务的奖」，不含任何进度上报（TaskActDataReport）。

统一约定
  * 每个方法返回 Result，不改全局状态，不抛异常给调用方（checkin 那边逐个 try 兜底）。
  * check_only=True 时只读：绝不调用任何会改变账号状态的接口。
  * 已签 / 已领一律 Result(ok=True, skipped=True)，这样重复跑不会重复领，也不会误报失败。
"""

from __future__ import annotations

import re
import time

from qm_base import (
    CODE_ALREADY_SIGNED,
    CODE_COIN_TASK_CLAIMED,
    CODE_COUPON_CLAIMED,
    COIN_LOTTERY_PLAY_ID,
    COIN_SIGN_ACT_ID,
    COIN_SIGN_SCENE_ID,
    DAILY_TASK_ACT_ID,
    DAILY_TASK_PAGES,
    LOTTERY_SIGN_ACT_ID,
    MODULE_LABELS,
    Result,
    clean_nick,
    now_cn,
    sleep,
)

# 会员福利站（h5 签名通道）
MOD_LVZ = "music.lvz.MuFest13TaskSvr"
MOD_SIGN = "music.vipcgi.RenewalPlaySignInCgi"
MOD_STAR = "music.vipcgi.StarWishTaskCgi"
MOD_STAR_LOTTERY = "music.vipcgi.StarWishLotteryCgi"
MOD_COUPON = "music.vipcgi.VipRenewalCouponCgi"
MOD_MONTH_GIFT = "music.vipcgi.VipRenewalMonthGiftCgi"
MOD_RENEW_LOTTERY = "music.vipcgi.VipRenewalLotteryCgi"

# 金币中心 / 活动中心（小程序或 App 活动通道）
MOD_COIN_SIGN = "music.actCenter.ActCenterSignNewSvr"
MOD_FLOOR = "music.activeCenter.FloorManagerSvr"
MOD_ACT_TASK = "music.activeCenter.ActTaskNewSvr"
MOD_COIN_LOTTERY = "music.actCenter.CoinLotterySvr"

# 星愿赛季默认 seasonID：ListStarWishTask 偶尔回 seasonID=0/空，但那不代表
# 「本赛季未开放」；ref 版底稿用 `or 7` 兜底，同账号同一天能正常查到券与激励档位。
DEFAULT_SEASON = 7

COUPON_TASK_TYPE = 502          # 星愿任务里 taskType=502 才是「领礼券」
COUPON_STATUS_READY = 1         # 礼券可领
COUPON_STATUS_DONE = 2          # 礼券已领
COUPON_STATUS_GONE = 3          # 已领完


# --------------------------------------------------------------------------
# 小工具
# --------------------------------------------------------------------------

def _data(node: dict) -> dict:
    return (node or {}).get("data") or {}


def _code(node: dict):
    return (node or {}).get("code")


def _ok(node: dict) -> bool:
    """节点级成功判定：外层 code 与 data.retCode 都必须是 0（缺字段按成功算）。"""
    if _code(node) not in (0, None):
        return False
    ret = _data(node).get("retCode")
    return ret in (0, None)


def _ret(data: dict):
    return data.get("retCode", data.get("Ret"))


def _dig_int(data, keys, default=0) -> int:
    """在浅层 + data.Info 里找第一个整数字段（各接口命名不统一）。"""
    pools = [data or {}, (data or {}).get("Info") or {}, (data or {}).get("info") or {}]
    for pool in pools:
        for key in keys:
            if key in pool:
                try:
                    return int(pool[key])
                except (TypeError, ValueError):
                    continue
    return default


def _prize_name(task: dict) -> str:
    """任务/奖品里的奖品名：PrizeList[0] 的 Name/Desc，兜底空串。"""
    for prize in (task or {}).get("PrizeList") or []:
        if not isinstance(prize, dict):
            continue
        name = prize.get("Name") or prize.get("Desc") or prize.get("prizeName")
        if name:
            return clean_nick(name)
    return ""


def _task_label(task: dict) -> str:
    name = clean_nick((task or {}).get("Name") or (task or {}).get("Title") or "")
    return name or (task or {}).get("ID") or "任务"


def _task_id(task: dict):
    return (task or {}).get("ID") or (task or {}).get("TaskID") or (task or {}).get("taskID")


def _continue_tasks(data: dict) -> list:
    """签到类接口的 ContinueTaskList → 任务 dict 列表。"""
    task_list = ((data.get("TaskListInfo") or {}).get("TaskList") or {})
    raw = task_list.get("ContinueTaskList") or task_list.get("TaskList") or {}
    if isinstance(raw, dict):
        return [v for v in raw.values() if isinstance(v, dict)]
    if isinstance(raw, list):
        return [v for v in raw if isinstance(v, dict)]
    return []


# --------------------------------------------------------------------------
# 业务实现
# --------------------------------------------------------------------------

class Tasks:
    def __init__(self, client, log):
        self.c = client
        self.log = log
        # 跨模块复用的上下文：星愿赛季、月度签到天数
        self.season = None
        self.signed_days = 0
        self.season_score = 0

    # -- 1. 任务中心每日签到 -------------------------------------------------
    def task_center_sign(self, check_only: bool = False) -> Result:
        name = MODULE_LABELS["task_center_sign"]
        data = _data(self.c.signed(MOD_LVZ, "EveryDaySignLvzScore", {"Cmd": "qry"}))
        ret = _ret(data)
        score = _dig_int(data, ("Total", "Score", "LvzScore", "TotalScore"), -1)
        score_txt = "，当前成长值 {}".format(score) if score > 0 else ""
        if ret == 20019:
            return Result("task_center_sign", name, True, "今日已签" + score_txt, skipped=True)
        if ret in (0, 20028):      # 20028 =「今天还未领取」，是正常态不是错误
            pass
        elif ret is not None:
            return Result("task_center_sign", name, False, "查询失败（Ret={}）".format(ret))
        if check_only:
            return Result("task_center_sign", name, True, "今日未签" + score_txt, skipped=True)

        after = _data(self.c.signed(MOD_LVZ, "EveryDaySignLvzScore", {"Cmd": "get"}))
        ret2 = _ret(after)
        if ret2 == 0:
            new_score = _dig_int(after, ("Total", "Score", "LvzScore", "TotalScore"), score)
            if new_score <= 0:                 # get 回包常不带总分，再查一次拿真实成长值
                try:
                    again = _data(self.c.signed(MOD_LVZ, "EveryDaySignLvzScore", {"Cmd": "qry"}))
                    new_score = _dig_int(again, ("Total", "Score", "LvzScore", "TotalScore"), 0)
                except Exception:              # noqa: BLE001 查不到就按 0 处理，不影响签到结果
                    new_score = 0
            gained = max(0, new_score - score) if score >= 0 and new_score else 0
            tail = "，当前成长值 {}".format(new_score) if new_score > 0 else ""
            return Result("task_center_sign", name, True,
                          ("签到成功 +{} 成长值".format(gained) if gained else "签到成功") + tail,
                          gained=gained)
        if ret2 == 20019:
            return Result("task_center_sign", name, True, "今日已签" + score_txt, skipped=True)
        return Result("task_center_sign", name, False, "签到失败（Ret={}）".format(ret2))

    # -- 2. 福利站每日签到（会员） -------------------------------------------
    def vip_sign(self, check_only: bool = False) -> Result:
        name = MODULE_LABELS["vip_sign"]
        # 注意：month 必须是 int。传字符串会被服务端判成非法参数并回 10006（伪装成鉴权失败）
        month = int(now_cn().strftime("%Y%m"))
        today = now_cn().day
        data = _data(self.c.signed(MOD_SIGN, "GetMonthSignInData", {"month": month}))
        days = [d for d in (data.get("days") or []) if isinstance(d, dict)]
        signed = [d for d in days if int(d.get("signInStatus") or 0) == 2]
        monthly = data.get("monthly") or {}
        try:
            total = int(monthly.get("signedDays") or monthly.get("totalSignedDays") or len(signed))
        except (TypeError, ValueError):
            total = len(signed)
        self.signed_days = total
        tail = "，本月已签 {}/{} 天".format(total, len(days) or 30)

        if today in [int(d.get("day") or 0) for d in signed]:
            return Result("vip_sign", name, True, "今日已签" + tail, skipped=True,
                          extra={"signed_days": total})
        if check_only:
            return Result("vip_sign", name, True, "今日未签" + tail, skipped=True,
                          extra={"signed_days": total})

        node = self.c.signed(MOD_SIGN, "RenewalPlaySignIn", {})
        data2 = _data(node)
        if not _ok(node) and _ret(data2) not in (0, CODE_ALREADY_SIGNED):
            return Result("vip_sign", name, False, "签到失败（ret={}）".format(_ret(data2)))
        if _ret(data2) == CODE_ALREADY_SIGNED:
            return Result("vip_sign", name, True, "今日已签" + tail, skipped=True,
                          extra={"signed_days": total})

        gift = ((data2.get("todayIncentive") or {}).get("incentiveName")
                or (data2.get("todayIncentive") or {}).get("name") or "")
        total += 1
        self.signed_days = total
        detail = "签到成功，本月已签 {}/{} 天".format(total, len(days) or 30)
        gained = 0
        m = re.match(r"(\d+)\s*成长值", gift or "")
        if m:
            gained = int(m.group(1))
        if gift:
            detail += "，今日奖励 {}".format(clean_nick(gift))
        return Result("vip_sign", name, True, detail, gained=gained,
                      extra={"signed_days": total})

    # -- 3. 星愿礼券 ---------------------------------------------------------
    def coupon(self, check_only: bool = False) -> Result:
        name = MODULE_LABELS["coupon"]
        data = _data(self.c.signed(MOD_STAR, "ListStarWishTask",
                                   {"source": "renewalplay_station"}))
        season = data.get("seasonID") or data.get("seasonId")
        tasks = [t for t in (data.get("tasks") or []) if isinstance(t, dict)]
        # seasonID=0 / 任务列表里没有 502 条目，都不等于「没有券池」。
        # ref 版实测同一账号同一天能查到 8 张可领券，所以这里不再提前退出，
        # 直接去查券池（与 ref 版 module_coupon 口径一致）。
        self.season = season or DEFAULT_SEASON
        coupon_tasks = [t for t in tasks if int(t.get("taskType") or 0) == COUPON_TASK_TYPE]

        info = _data(self.c.signed(MOD_COUPON, "QueryVipRenewCouponInfo", {}))
        coupons = [c for c in (info.get("couponInfos") or info.get("couponList")
                               or info.get("coupons") or [])
                   if isinstance(c, dict)]
        if not coupons:
            return Result("coupon", name, True, "暂无礼券可领", skipped=True)

        ready = [c for c in coupons if int(c.get("status") or 0) == COUPON_STATUS_READY]
        done_cnt = len([c for c in coupons if int(c.get("status") or 0) in
                        (COUPON_STATUS_DONE, COUPON_STATUS_GONE)])
        stat = "共 {} 张，可领 {} 张，已领 {} 张".format(len(coupons), len(ready), done_cnt)
        if not ready:
            return Result("coupon", name, True, "无待领礼券（{}）".format(stat), skipped=True)
        if check_only:
            return Result("coupon", name, True, "待领 {} 张（{}）".format(len(ready), stat),
                          skipped=True)

        claimed, fail = [], []
        for item in ready[:4]:                       # 一次最多领 4 张，防接口抽风
            coupon_id = item.get("couponID") or item.get("couponId") or item.get("id")
            if not coupon_id:
                continue
            try:
                res = _data(self.c.signed(MOD_COUPON, "ClaimVipRenewCoupon",
                                          {"couponID": coupon_id}))
            except Exception as exc:               # noqa: BLE001 单张失败不影响其它张
                fail.append(str(exc)[:40])
                continue
            code = _ret(res)
            # ClaimVipRenewCoupon 的 data 里通常没有 retCode/Ret（成功时 _ret 回 None），
            # 而 signed() 内部已经把外层/业务 code 校验过，能走到这里就是成功。
            # 以前把 None 当失败，会误报「领取失败」并反复重试同一张券。
            if code in (0, CODE_COUPON_CLAIMED, None):
                title = clean_nick(item.get("couponName") or item.get("name") or "")
                claimed.append(title or str(coupon_id))
            else:
                fail.append("{}:code={}".format(coupon_id, code))
            sleep(0.6)

        if claimed:
            detail = "领取 {} 张：{}".format(len(claimed), "、".join(claimed))
            if fail:
                detail += "（{} 张失败）".format(len(fail))
            return Result("coupon", name, True, detail)
        return Result("coupon", name, False, "礼券领取失败：{}".format("；".join(fail) or "无可用券"))

    # -- 4. 星愿赛季旅程激励 -------------------------------------------------
    def incentives(self, check_only: bool = False) -> Result:
        name = MODULE_LABELS["incentives"]
        season = self.season
        if not season:
            season = _data(self.c.signed(MOD_STAR, "ListStarWishTask",
                                         {"source": "renewalplay_station"})).get("seasonID")
            self.season = season
        # seasonID 为空/0 只说明任务列表没带赛季号，不能直接判「本赛季未开放」。
        # 回退到默认赛季先查一次，只有 GetIncentives 本身失败才跳过（与 ref 版口径一致）。
        season = season or DEFAULT_SEASON

        try:
            data = _data(self.c.signed(MOD_STAR_LOTTERY, "GetIncentives", {"seasonID": season}))
        except Exception as exc:                       # noqa: BLE001 seasonID 不匹配/接口异常
            return Result("incentives", name, True,
                          "旅程激励查询失败（seasonID={}）：{}，跳过".format(season, str(exc)[:60]),
                          skipped=True)
        items = [i for i in (data.get("incentives") or data.get("list") or [])
                 if isinstance(i, dict)]
        if not items:
            return Result("incentives", name, True, "本赛季无旅程激励", skipped=True)
        ready = [i for i in items if int(i.get("status") or 0) == 1]
        got = len([i for i in items if int(i.get("status") or 0) in (2, 3)])
        stat = "共 {} 档，可领 {} 档，已领 {} 档".format(len(items), len(ready), got)
        if not ready:
            return Result("incentives", name, True, "无待领激励（{}）".format(stat), skipped=True)
        if check_only:
            return Result("incentives", name, True, "待领 {} 档（{}）".format(len(ready), stat),
                          skipped=True)

        res = _data(self.c.signed(MOD_STAR_LOTTERY, "ClaimIncentives", {"seasonID": season}))
        code = _ret(res)
        if code in (0, None):
            return Result("incentives", name, True, "已领取 {} 档奖励".format(len(ready)))
        return Result("incentives", name, False, "领取失败（ret={}）".format(code), extra=stat)

    # -- 5. 月签满 28 天里程碑 ----------------------------------------------
    def month_milestone(self, check_only: bool = False) -> Result:
        name = MODULE_LABELS["month_milestone"]
        month = int(now_cn().strftime("%Y%m"))   # 必须 int，字符串会回 10006
        data = _data(self.c.signed(MOD_SIGN, "GetMonthSignInMilestoneIncentive",
                                   {"month": month}))
        items = [i for i in (data.get("milestoneIncentive") or data.get("incentives")
                             or data.get("list") or []) if isinstance(i, dict)]
        if not items:
            return Result("month_milestone", name, True, "本月无里程碑配置", skipped=True)
        ready = [i for i in items
                 if int(i.get("incentiveStatus") or i.get("status") or 0) == 1]
        stat = "共 {} 档，可领 {} 档".format(len(items), len(ready))
        if not ready:
            return Result("month_milestone", name, True, "暂无可领里程碑（{}）".format(stat),
                          skipped=True)
        # 接口要求带上当月签到天数；天数不够就别硬领（会白跑一次失败）
        sign = _data(self.c.signed(MOD_SIGN, "GetMonthSignInData", {"month": month}))
        days = [d for d in (sign.get("days") or []) if isinstance(d, dict)]
        signed_days = len([d for d in days if int(d.get("signInStatus") or 0) == 2])
        need = max([int(i.get("signInDay") or 0) for i in ready] or [28]) or 28
        if signed_days < need:
            return Result("month_milestone", name, True,
                          "本月已签 {} 天，未达 {} 天门槛（{}）".format(signed_days, need, stat),
                          skipped=True, extra={"signed_days": signed_days})
        if check_only:
            return Result("month_milestone", name, True, "待领 {} 档（{}）".format(len(ready), stat),
                          skipped=True, extra={"signed_days": signed_days})
        node = self.c.signed(MOD_SIGN, "ClaimMilestoneIncentive",
                             {"month": month, "signInDay": signed_days})
        data2 = _data(node)
        code = _ret(data2)
        if _ok(node) or code in (0, None):
            return Result("month_milestone", name, True,
                          "已领取里程碑（本月已签 {} 天）".format(signed_days),
                          extra={"signed_days": signed_days})
        return Result("month_milestone", name, False, "领取失败（ret={}）".format(code))

    # -- 6. 月度好礼池 -------------------------------------------------------
    def monthly_gift(self, check_only: bool = False) -> Result:
        name = MODULE_LABELS["monthly_gift"]
        data = _data(self.c.signed(MOD_MONTH_GIFT, "QueryVipRenewalMonthlyGiftPool", {}))
        # 真实结构：data.giftPools[]，每项 {poolType, poolStatus, gift:{giftName,availableStock}}
        pools = [p for p in (data.get("giftPools") or []) if isinstance(p, dict)]
        if not pools and data.get("poolStatus") is not None:
            pools = [data]                                  # 兼容单池老结构
        if not pools:
            return Result("monthly_gift", name, True, "本月无好礼池", skipped=True)

        def _gift(pool):
            return pool.get("gift") or {}

        claimable = [p for p in pools
                     if int(p.get("poolStatus") or 0) == 3
                     and int(_gift(p).get("availableStock") or 0) > 0]
        statuses = "、".join("池{}状态{}库存{}".format(
            p.get("poolType"), p.get("poolStatus"), int(_gift(p).get("availableStock") or 0))
            for p in pools)
        if not claimable:
            soon = min([int(_gift(p).get("nextStockRefreshTime") or 0) for p in pools] or [0])
            tail = ""
            if soon > 0:
                tail = "，下次补货 {}".format(
                    time.strftime("%m-%d %H:%M", time.localtime(soon)))
            return Result("monthly_gift", name, True, "无可领好礼（{}）{}".format(statuses, tail),
                          skipped=True)
        if check_only:
            titles = "、".join(clean_nick(_gift(p).get("giftName") or "好礼") for p in claimable)
            return Result("monthly_gift", name, True, "可领：{}".format(titles), skipped=True)

        got, fail = [], []
        for pool in claimable[:2]:                          # 一次最多领 2 个池，防抽风
            title = clean_nick(_gift(pool).get("giftName") or "好礼")
            param = {"giftPoolType": pool.get("poolType"), "tab": "cjhy"}
            try:
                data2 = _data(self.c.signed(MOD_MONTH_GIFT,
                                            "ReceiveVipRenewalMonthlyGift", param))
            except Exception as exc:                       # noqa: BLE001 单池失败不影响其它池
                fail.append("{}（{}）".format(title, str(exc)[:30]))
                continue
            code = _ret(data2)
            if code in (0, None):
                got.append(title)
            else:
                fail.append("{}（ret={}）".format(title, code))
        if got:
            return Result("monthly_gift", name, True,
                          "领取成功：{}".format("、".join(got)) +
                          ("；失败：{}".format("；".join(fail)) if fail else ""))
        return Result("monthly_gift", name, False, "领取失败：{}".format("；".join(fail)))

    # -- 7. 会员臻享抽奖 -----------------------------------------------------
    def vip_lottery(self, check_only: bool = False) -> Result:
        name = MODULE_LABELS["vip_lottery"]
        data = _data(self.c.signed(MOD_RENEW_LOTTERY, "QueryVipRenewDrawInfo", {}))
        try:
            chances = int(data.get("lotteryCount") or data.get("drawCount")
                          or data.get("chance") or 0)
        except (TypeError, ValueError):
            chances = 0
        if chances <= 0:
            return Result("vip_lottery", name, True, "暂无抽奖次数", skipped=True)
        if check_only:
            return Result("vip_lottery", name, True,
                          "可抽 {} 次（未抽，--check 只读）".format(chances), skipped=True)

        prizes, stop = [], ""
        for _ in range(min(chances, 10)):          # 次数是免费的，尽量抽完；10 次/日足够
            res = _data(self.c.signed(MOD_RENEW_LOTTERY, "DrawVipRenewActivity",
                                      {"lotteryPageType": 1}))
            if _ret(res) not in (0, None):
                stop = "ret={}{}".format(_ret(res),
                                         "（" + clean_nick(res.get("msg") or res.get("Msg") or "") + "）"
                                         if (res.get("msg") or res.get("Msg")) else "")
                break
            prize = (res.get("prize") or {}).get("prizeName") or \
                    (res.get("prize") or {}).get("name") or "已抽奖"
            prizes.append(clean_nick(prize))
            sleep(0.8)
        if not prizes:
            return Result("vip_lottery", name, False, "抽奖失败（无回包或次数不足）")
        return Result("vip_lottery", name, True, "抽奖 {} 次：{}{}".format(
            len(prizes), "、".join(prizes),
            "；随后中止（{}）".format(stop) if stop else ""))

    # -- 8. 金币中心签到 -----------------------------------------------------
    def coin_sign(self, check_only: bool = False) -> Result:
        name = MODULE_LABELS["coin_sign"]
        act, scene = COIN_SIGN_ACT_ID, COIN_SIGN_SCENE_ID
        nodes = self.c.multi([
            ("req_0", MOD_COIN_SIGN, "GetSignInSummary", {"ActID": act}),
            ("req_1", MOD_COIN_SIGN, "GetSignInTaskList", {"ActID": act, "ScenesID": scene}),
        ], channel="mina")
        summary = _data(nodes.get("req_0"))
        tasks = _data(nodes.get("req_1"))
        if not _ok(nodes.get("req_1")) and not _ok(nodes.get("req_0")):
            return Result("coin_sign", name, False,
                          "查询失败（code={}/{}）".format(_code(nodes.get("req_0")),
                                                         _code(nodes.get("req_1"))))
        info = tasks.get("Info") or summary.get("Info") or {}
        task_list = _continue_tasks(tasks)
        signed = bool(info.get("IsSignIn"))
        coins = _dig_int(summary, ("CoinNum", "Coin", "TotalCoin"), 0)

        if signed:
            detail = "今日已签" + ("，金币 {}".format(coins) if coins else "")
            return self._coin_after_sign(name, signed=True, tasks=task_list,
                                        check_only=check_only, detail=detail)
        if check_only:
            return Result("coin_sign", name, True, "今日未签（--check 只读）", skipped=True)

        res = _data(self.c.mina(MOD_COIN_SIGN, "SignIn", {"ActID": act, "ScenesID": scene}))
        ok_sign = (int(res.get("retCode") or 0) == 0 and
                   bool((res.get("Info") or {}).get("IsSignIn")))
        if not ok_sign:
            return Result("coin_sign", name, False,
                          "签到失败（retCode={}）".format(res.get("retCode")))
        sleep(0.8)
        # 签完再拉一次任务列表，领今天的签到奖励
        after = _data(self.c.multi([
            ("req_0", MOD_COIN_SIGN, "GetSignInTaskList", {"ActID": act, "ScenesID": scene}),
        ], channel="mina").get("req_0"))
        task_list = _continue_tasks(after) or task_list
        return self._coin_after_sign(name, signed=False, tasks=task_list,
                                    check_only=False, detail="签到成功")

    def _coin_after_sign(self, name, signed, tasks, check_only, detail) -> Result:
        """签到之后领取「已完成」的签到任务奖励，金币数累加到 Result.coins。"""
        act, scene = COIN_SIGN_ACT_ID, COIN_SIGN_SCENE_ID
        claimable = [t for t in tasks if int(t.get("State") or 0) == 2]
        if not claimable:
            return Result("coin_sign", name, True, detail, skipped=signed)
        if check_only:
            return Result("coin_sign", name, True,
                          "{}，另有 {} 个奖励待领".format(detail, len(claimable)), skipped=True)

        got, coins = 0, 0
        for task in claimable[:5]:
            task_id = _task_id(task)
            if not task_id:
                continue
            res = _data(self.c.mina(MOD_COIN_SIGN, "AwardPrize",
                                    {"ActID": act, "ScenesID": scene, "TaskID": task_id}))
            code = int(res.get("retCode") if res.get("retCode") is not None else 0)
            if code in (0, CODE_COIN_TASK_CLAIMED):
                got += 1
                coins += _dig_int(res, ("awardValue", "RewardGold", "coinNum", "coin"), 0)
            sleep(0.5)
        if got:
            detail += "，领 {} 个奖励".format(got)
        if coins:
            detail += " +{} 金币".format(coins)
        return Result("coin_sign", name, True, detail, coins=coins, skipped=signed and not got)

    # -- 9. 金币抽奖活动签到（附属签到） -------------------------------------
    def coin_lottery_sign(self, check_only: bool = False) -> Result:
        name = MODULE_LABELS["coin_lottery_sign"]
        act = LOTTERY_SIGN_ACT_ID
        nodes = self.c.multi([
            ("req_0", MOD_COIN_SIGN, "GetSignInSummary", {"ActID": act}),
            ("req_1", MOD_COIN_SIGN, "GetSignInTaskList", {"ActID": act}),
        ], channel="app", ct=1, cv=200605, mesh="DevopsCoinCenter3")
        summary = _data(nodes.get("req_0"))
        tasks = _data(nodes.get("req_1"))
        if not _ok(nodes.get("req_1")) and not _ok(nodes.get("req_0")):
            return Result("coin_lottery_sign", name, False,
                          "查询失败（code={}/{})".format(_code(nodes.get("req_0")),
                                                         _code(nodes.get("req_1"))))
        info = tasks.get("Info") or summary.get("Info") or {}
        if bool(info.get("IsSignIn")):
            return Result("coin_lottery_sign", name, True, "今日已签", skipped=True)
        if check_only:
            return Result("coin_lottery_sign", name, True, "今日未签（--check 只读）", skipped=True)

        res = _data(self.c.app(MOD_COIN_SIGN, "SignIn", {"ActID": act},
                              ct=1, cv=200605, mesh="DevopsCoinCenter3",
                              cgi_key="SignIn"))
        ok_sign = int(res.get("retCode") or 0) == 0 and \
            bool((res.get("Info") or {}).get("IsSignIn"))
        if not ok_sign:
            return Result("coin_lottery_sign", name, False,
                          "签到失败（retCode={}）".format(res.get("retCode")))
        return Result("coin_lottery_sign", name, True, "签到成功（抽奖券 +1）")

    # -- 10. 领取「已完成」的每日任务奖励 ------------------------------------
    def daily_task_claim(self, check_only: bool = False) -> Result:
        name = MODULE_LABELS["daily_task_claim"]
        tasks, hit_page = self._fetch_daily_tasks()
        if tasks is None:
            return Result("daily_task_claim", name, False, "任务列表拉取失败（各页面均无回包）")
        if not tasks:
            return Result("daily_task_claim", name, True, "今日无每日任务（活动未开）", skipped=True)

        # State==2 = 已完成待领；State==3 = 已领完；Type==600 是定时领金币，留给用户手动
        claimable = []
        for task in tasks:
            if int(task.get("State") or 0) != 2:
                continue
            if int(task.get("Type") or 0) == 600:
                continue
            # 必须有真金白银（Type=12 金币且 Value>0）的奖，Value=0 的是占位任务
            coins_prize = [p for p in (task.get("PrizeList") or [])
                           if isinstance(p, dict) and int(p.get("Type") or 0) == 12
                           and int(p.get("Value") or 0) > 0]
            if not coins_prize:
                continue
            task["_coins"] = int(coins_prize[0].get("Value") or 0)
            claimable.append(task)
        if not claimable:
            done = len([t for t in tasks if int(t.get("State") or 0) == 3])
            return Result("daily_task_claim", name, True,
                          "无可领任务（共 {} 个，已完成 {} 个）".format(len(tasks), done),
                          skipped=True)
        if check_only:
            return Result("daily_task_claim", name, True,
                          "待领 {} 个任务奖励（--check 只读）：{}".format(
                              len(claimable),
                              "、".join(_task_label(t) for t in claimable[:5])), skipped=True)

        claimed, coins, fails = [], 0, 0
        for task in claimable[:12]:
            task_id = _task_id(task)
            act_id = task.get("_actID") or DAILY_TASK_ACT_ID
            if not task_id:
                continue
            try:
                res = _data(self.c.app(MOD_ACT_TASK, "AwardTaskPrize",
                                       {"actID": act_id, "TaskID": task_id},
                                       ct=23, cv=0, mesh="DevopsBase",
                                       cgi_key="AwardTaskPrize"))
            except Exception:                      # noqa: BLE001 单个失败继续
                fails += 1
                continue
            code = int(res.get("retCode") if res.get("retCode") is not None else 0)
            if code == 0:
                claimed.append(_task_label(task))
                coins += _dig_int(res, ("awardValue", "RewardGold", "coinNum", "coin"), 0)
            else:
                fails += 1
            sleep(0.7)

        if not claimed:
            return Result("daily_task_claim", name, False,
                          "{} 个奖励领取失败".format(fails or len(claimable)))
        detail = "领取 {} 个任务奖励：{}".format(len(claimed), "、".join(claimed[:6]))
        if len(claimed) > 6:
            detail += " 等"
        if coins:
            detail += "，共 +{} 金币".format(coins)
        if fails:
            detail += "（{} 个失败）".format(fails)
        return Result("daily_task_claim", name, True, detail, coins=coins)

    def _fetch_daily_tasks(self):
        """按 DAILY_TASK_PAGES 顺序试；返回 (任务列表, 命中的 pageID)，全失败返回 (None, None)。"""
        for page_id, floors in DAILY_TASK_PAGES:
            try:
                node = self.c.app(MOD_FLOOR, "GetFloors", {
                    "Release": 1, "PageID": page_id, "PersonalityMode": 1,
                    "FloorIDs": floors,
                }, ct=1, cv=200605, mesh="DevopsCoinCenter3", cgi_key="GetFloors")
            except Exception as exc:               # noqa: BLE001 换下一个页面
                self.log("每日任务", "页面 {} 拉取失败：{}".format(page_id, str(exc)[:60]))
                continue
            data = _data(node)
            if not _ok(node) and not data.get("Floors"):
                continue
            tasks = []
            for floor in data.get("Floors") or []:
                for item in (floor or {}).get("ItemList") or []:
                    conf = (item or {}).get("ResourceConf")
                    if isinstance(conf, str):
                        try:
                            import json
                            conf = json.loads(conf)
                        except ValueError:
                            continue
                    if not isinstance(conf, dict):
                        continue
                    act_id = conf.get("ActID") or DAILY_TASK_ACT_ID
                    module_conf = conf.get("ActTaskModule") or {}
                    for task in module_conf.get("TaskList") or []:
                        if isinstance(task, dict):
                            task = dict(task)
                            task["_actID"] = act_id
                            if "PrizeList" not in task and module_conf.get("PrizeList"):
                                task["PrizeList"] = module_conf.get("PrizeList")
                            tasks.append(task)
            if tasks:
                return tasks, page_id
        return None, None

    # -- 11. 金币抽奖（消耗金币，默认关） ------------------------------------
    def coin_lottery_draw(self, check_only: bool = False) -> Result:
        name = MODULE_LABELS["coin_lottery_draw"]
        param = {"Param": 1, "Playid": COIN_LOTTERY_PLAY_ID}
        try:
            data = _data(self.c.app(MOD_COIN_LOTTERY, "GetCoinUserInfo", param,
                                    ct=1, cv=200605, mesh="DevopsCoinCenter3",
                                    cgi_key="GetCoinUserInfo"))
        except Exception as exc:                    # noqa: BLE001
            return Result("coin_lottery_draw", name, False, "查询失败：{}".format(str(exc)[:60]))
        remain = _dig_int(data, ("lotteryRemain", "lotteryRemainNum", "remain"), 0)
        if remain <= 0:
            return Result("coin_lottery_draw", name, True, "无剩余抽奖次数", skipped=True)
        if check_only:
            return Result("coin_lottery_draw", name, True,
                          "剩 {} 次（--check 只读，不消耗金币）".format(remain), skipped=True)

        gifts, coins = [], 0
        for _ in range(min(remain, 10)):
            try:
                res = _data(self.c.app(MOD_COIN_LOTTERY, "UserCoinLottery", param,
                                       ct=1, cv=200605, mesh="DevopsCoinCenter3",
                                       cgi_key="UserCoinLottery"))
            except Exception:                       # noqa: BLE001
                break
            if int(res.get("retCode") if res.get("retCode") is not None else 0) != 0:
                break
            gift = res.get("lotteryGift")
            if isinstance(gift, str):
                text = gift.strip()
                if text.startswith("{"):            # 有的回包把奖品塞成 JSON 字符串
                    try:
                        import json
                        gift = json.loads(text)
                    except ValueError:
                        gift = text
            if isinstance(gift, dict):
                label = clean_nick(gift.get("giftName") or gift.get("prizeName")
                                   or gift.get("name") or "")
                value = gift.get("awardValue") or gift.get("RewardGold") or 0
                try:
                    value = int(value)
                except (TypeError, ValueError):
                    value = 0
                gifts.append("{} +{}".format(label, value) if label and value
                             else (label or "已领取"))
                coins += value
            elif isinstance(gift, str) and gift:
                gifts.append(clean_nick(gift))
            else:
                gifts.append("已领取")
            coins += _dig_int(res, ("awardValue", "RewardGold", "coinNum", "coin"), 0)
            sleep(0.4)
        if not gifts:
            return Result("coin_lottery_draw", name, False, "抽奖失败（接口未返回奖品）")
        detail = "抽奖 {} 次：{}".format(len(gifts), "、".join(gifts[:8]))
        return Result("coin_lottery_draw", name, True, detail, coins=coins)
