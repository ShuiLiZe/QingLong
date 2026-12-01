"""QQ音乐 App 端（金币中心 / 活动中心）任务模块。

与网页端共用同一条 h5 签名通道：u6.y.qq.com/cgi-bin/musics.fcg + qm_keyst，
差别只在 comm：App 金币中心用 ct=11 / cv=21000508 / mesh_devops=DevopsCoinCenter3，
任务领奖用 ct=23 / cv=0 / mesh_devops=DevopsBase。

任务清单来自 FloorManagerSvr/GetFloors 的楼层 ResourceConf，按 State 判定：
  0 = 未开始   1 = 进行中   2 = 可领奖
领取走 ActTaskNewSvr/AwardTaskPrize，成功判 req_0.data.retCode == 0。
"""
from __future__ import annotations

import json
import os
import random
import time

from qm_base import MODULE_LABELS, Result, env_int, mask, redact, sleep
from qm_tasks import MOD_ACT_TASK, MOD_COIN_SIGN, MOD_FLOOR

APP_COIN_COMM = {"ct": 11, "cv": 21000508, "mesh_devops": "DevopsCoinCenter3"}
APP_TASK_COMM = {"ct": 23, "cv": 0, "mesh_devops": "DevopsBase"}
APP_REPORT_COMM = {"ct": 23, "cv": 0, "mesh_devops": ""}

FLOOR_PAGES = (
    ("18NtBy", [71, 98, 100, 99, 77]),
    ("songpopup", [81, 84, 85]),
)

TIMER_MODULE_ID = "ZGp4ja"
COIN_SIGN_ACT_ID = "Z25hHGi"
COIN_SIGN_SCENE = "2"

# 行为类任务（需要「做过动作」才 State=2）：听歌时长 / 分享 / 收藏
BEHAVIOR_TYPES = {1: "听歌", 7: "分享", 8: "收藏歌曲", 36: "收藏有声书"}
AD_TYPES = {1003, 8000}


def _data(node):
    d = node.get("data") if isinstance(node, dict) else None
    return d if isinstance(d, dict) else {}


def _ret(node):
    d = _data(node)
    for k in ("retCode", "Ret", "ret"):
        if k in d:
            try:
                return int(d[k])
            except (TypeError, ValueError):
                pass
    return None


def _prizes(task):
    out = []
    for p in task.get("PrizeList") or []:
        if not isinstance(p, dict):
            continue
        try:
            out.append((int(p.get("Type") or 0), int(p.get("Value") or 0)))
        except (TypeError, ValueError):
            continue
    return out


def _task_label(task):
    name = (task.get("Name") or "").strip() or task.get("ID", "?")
    gift = [v for t, v in _prizes(task) if t == 12 and v > 0]
    if gift:
        return "{} +{}金币".format(name, "/".join(str(g) for g in gift))
    return name


def _parse_floor_tasks(floors):
    tasks = []
    for floor in floors or []:
        if not isinstance(floor, dict):
            continue
        title = floor.get("Title") or ""
        for item in floor.get("ItemList") or []:
            if not isinstance(item, dict):
                continue
            raw = item.get("ResourceConf")
            conf = {}
            if isinstance(raw, str):
                try:
                    conf = json.loads(raw)
                except ValueError:
                    conf = {}
            elif isinstance(raw, dict):
                conf = raw
            mod = conf.get("ActTaskModule") if isinstance(conf, dict) else None
            if not isinstance(mod, dict):
                continue
            act_id = conf.get("ActID") or "Z1NRf2o"
            for task in mod.get("TaskList") or []:
                if not isinstance(task, dict):
                    continue
                task = dict(task)
                task["_actID"] = task.get("_actID") or act_id
                task["_floor"] = title
                tasks.append(task)
    return tasks


class AppTasks(object):
    """App 端任务：沿用 Tasks 的调用约定，方法名即模块名。"""

    def __init__(self, client, log):
        self.c = client
        self.log = log
        self._cache = None

    # ---------------- 采集 ----------------

    def _floors(self, page, ids):
        node = self.c.signed(MOD_FLOOR, "GetFloors", {
            "Release": 1, "PageID": page, "PersonalityMode": 1, "FloorIDs": ids,
        }, comm_extra=APP_COIN_COMM)
        d = _data(node)
        if node.get("code") not in (0, None) and not d:
            raise RuntimeError("GetFloors({}) 失败 code={}".format(page, node.get("code")))
        return d.get("Floors") or []

    def tasks(self):
        if self._cache is not None:
            return self._cache
        all_tasks, seen = [], set()
        for page, ids in FLOOR_PAGES:
            try:
                floors = self._floors(page, ids)
            except Exception as exc:  # 单页失败不影响其它页
                self.log.warn("楼层 {} 查询失败：{}".format(page, redact(str(exc))))
                continue
            for task in _parse_floor_tasks(floors):
                tid = task.get("ID")
                if not tid or tid in seen:
                    continue
                seen.add(tid)
                all_tasks.append(task)
        self._cache = all_tasks
        return all_tasks

    def _timer_tasks(self):
        node = self.c.signed(MOD_ACT_TASK, "GetTaskModules", {
            "actID": "Z1NRf2o", "taskModuleIDs": [TIMER_MODULE_ID],
        }, comm_extra=APP_TASK_COMM)
        d = _data(node)
        mods = d.get("taskModules") or {}
        mod = mods.get(TIMER_MODULE_ID) if isinstance(mods, dict) else None
        return list((mod or {}).get("TaskList") or [])

    def _coin_sign_tasks(self):
        node = self.c.signed(MOD_COIN_SIGN, "GetSignInTaskList", {
            "ActID": COIN_SIGN_ACT_ID, "ScenesID": COIN_SIGN_SCENE,
        }, comm_extra=APP_COIN_COMM)
        d = _data(node)
        info = d.get("Info") or {}
        return list(info.get("TaskList") or d.get("TaskList") or [])

    # ---------------- 动作 ----------------

    def _award(self, act_id, task_id):
        node = self.c.signed(MOD_ACT_TASK, "AwardTaskPrize", {
            "actID": act_id, "TaskID": task_id,
        }, comm_extra=APP_TASK_COMM)
        ret = _ret(node)
        d = _data(node)
        coins = 0
        try:
            coins = int(d.get("awardValue") or 0)
        except (TypeError, ValueError):
            coins = 0
        return ret, coins, d

    def _report(self, act_id, task_id, act_data=1):
        # 参数与 App 抓包一致：fromID + 空 mesh + URL 带 _webcgikey（缺了会被 100018/100023 拒）
        node = self.c.signed(MOD_ACT_TASK, "TaskActDataReport", {
            "actID": act_id, "taskID": task_id, "actData": act_data, "fromID": "toptab",
        }, comm_extra=APP_REPORT_COMM, cgi_key="TaskActDataReport")
        return _ret(node) in (0, None)

    def _claim_ready(self, tasks, name, check_only):
        res = Result("app_task_claim", name, True, "")
        ready = [t for t in tasks
                 if int(t.get("State") or 0) == 2
                 and any(tp == 12 and v > 0 for tp, v in _prizes(t))]
        if not ready:
            res.skipped = "无可领任务"
            res.detail = "今日任务已领完（共 {} 个任务）".format(len(tasks))
            return res
        if check_only:
            res.ok = True
            res.skipped = "体检"
            res.detail = "{} 个可领：{}".format(len(ready), "、".join(_task_label(t) for t in ready[:12]))
            return res
        done, coins, fails = [], 0, []
        for task in ready:
            act = task.get("_actID") or "Z1NRf2o"
            try:
                ret, gain, _ = self._award(act, task.get("ID"))
            except Exception as exc:
                fails.append("{}:{}".format(task.get("ID"), redact(str(exc))))
                continue
            if ret == 0:
                coins += gain
                done.append(_task_label(task) if gain else (task.get("Name") or task.get("ID")))
            elif ret in (100004, 14816772):
                continue  # 已领过，幂等跳过
            else:
                fails.append("{} ret={}".format(task.get("ID"), ret))
            sleep(random.uniform(0.6, 1.4))
        if coins:
            res.coins = coins
        if done:
            res.ok = True
            res.detail = "领取 {} 项：{}".format(len(done), "、".join(done[:12]))
        if fails:
            res.ok = bool(done)
            tail = "；失败 {} 项（{}）".format(len(fails), "、".join(fails[:4]))
            res.detail = (res.detail or "未领到奖励") + tail
        elif not done:
            res.skipped = "无新增"
            res.detail = "接口未返回可领奖励"
        if coins:
            res.detail = (res.detail or "") + "（合计 +{} 金币）".format(coins)
        return res

    # ---------------- 模块 ----------------

    def app_task_claim(self, check_only: bool = False) -> Result:
        """楼层 + 定时宝箱 + 金币连签里所有 State==2 的任务一次领完。"""
        name = MODULE_LABELS.get("app_task_claim", "App 任务领奖")
        tasks = list(self.tasks())
        try:
            tasks += self._timer_tasks()
        except Exception as exc:
            self.log.warn("定时宝箱查询失败：{}".format(redact(str(exc))))
        try:
            tasks += self._coin_sign_tasks()
        except Exception as exc:
            self.log.warn("金币连签任务查询失败：{}".format(redact(str(exc))))
        return self._claim_ready(tasks, name, check_only)

    def app_task_report(self, check_only: bool = False) -> Result:
        """行为类任务（听歌/分享/收藏）：按 App 同款上报接口推进并领奖。"""
        name = MODULE_LABELS.get("app_task_report", "App 行为任务")
        limit = env_int("QQMUSIC_REPORT_MAX", 10)
        res = Result("app_task_report", name, True, "")
        todo = [t for t in self.tasks()
                if int(t.get("State") or 0) == 1
                and int(t.get("Type") or 0) in BEHAVIOR_TYPES
                and int(t.get("TaskFinishTime") or 0) >= 0]
        if not todo:
            res.skipped = "无待做任务"
            res.detail = "听歌/分享/收藏任务均已完成"
            return res
        if check_only:
            res.ok = True
            res.skipped = "体检"
            res.detail = "{} 个待做：{}".format(
                len(todo), "、".join(t.get("Name") or t.get("ID") for t in todo[:8]))
            return res
        done, coins, blocked = [], 0, []
        for task in todo[:limit]:
            tid = task.get("ID")
            act = task.get("_actID") or "Z1NRf2o"
            try:
                ok = self._report(act, tid)
            except Exception as exc:
                blocked.append("{}:{}".format(tid, redact(str(exc))))
                continue
            if not ok:
                blocked.append("{} 上报被拒".format(tid))
                continue
            sleep(random.uniform(1.0, 2.2))
            try:
                ret, gain, _ = self._award(act, tid)
            except Exception as exc:
                blocked.append("{}:{}".format(tid, redact(str(exc))))
                continue
            if ret == 0:
                coins += gain
                done.append(task.get("Name") or tid)
            elif ret not in (100004, 14816772):
                blocked.append("{} ret={}".format(tid, ret))
            sleep(random.uniform(1.0, 2.0))
        if coins:
            res.coins = coins
        if done:
            res.ok = True
            res.detail = "完成 {} 项：{}".format(len(done), "、".join(done[:8]))
            if coins:
                res.detail += "（+{} 金币）".format(coins)
        else:
            res.skipped = "未生效"
            res.detail = "上报后仍不可领（服务端未计入）"
        if blocked:
            res.ok = bool(done)
            res.detail = (res.detail or "") + "；{} 项未成（{}）".format(
                len(blocked), "、".join(blocked[:3]))
        return res

    def app_ad_task(self, check_only: bool = False) -> Result:
        """看视频/广告类任务：先按 App 协议上报，再尝试领奖。"""
        name = MODULE_LABELS.get("app_ad_task", "App 看视频任务")
        limit = env_int("QQMUSIC_AD_MAX", 12)
        res = Result("app_ad_task", name, True, "")
        todo = [t for t in self.tasks()
                if int(t.get("State") or 0) == 1 and int(t.get("Type") or 0) in AD_TYPES]
        if not todo:
            res.skipped = "无待做任务"
            res.detail = "广告类任务均已完成"
            return res
        if check_only:
            res.ok = True
            res.skipped = "体检"
            res.detail = "{} 个待做广告任务（本次最多做 {}）".format(len(todo), limit)
            return res
        done, coins, blocked = [], 0, []
        for task in todo[:limit]:
            tid = task.get("ID")
            act = task.get("_actID") or "Z1NRf2o"
            try:
                if not self._report(act, tid):
                    blocked.append("{} 上报被拒".format(tid))
                    continue
                sleep(random.uniform(2.5, 5.0))
                ret, gain, _ = self._award(act, tid)
            except Exception as exc:
                blocked.append("{}:{}".format(tid, redact(str(exc))))
                continue
            if ret == 0:
                coins += gain
                done.append(task.get("Name") or tid)
            elif ret not in (100004, 14816772):
                blocked.append("{} ret={}".format(tid, ret))
            sleep(random.uniform(2.0, 4.0))
        if coins:
            res.coins = coins
        if done:
            res.ok = True
            res.detail = "完成 {} 项（+{} 金币）".format(len(done), coins)
        else:
            res.skipped = "未生效"
            res.detail = "上报后仍不可领（广告计时未满足）"
        if blocked:
            res.ok = bool(done)
            res.detail = (res.detail or "") + "；{} 项未成（{}）".format(
                len(blocked), "、".join(blocked[:3]))
        return res
