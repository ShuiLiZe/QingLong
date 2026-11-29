# -*- coding: utf-8 -*-
"""
中国联通 Python 版 v1.2.1

包含以下功能:
1. 首页签到 (话费红包/积分)
2. 联通祝福 (各类抽奖)
3. 天天领现金 (每日打卡/立减金)
4. 权益超市 (普通任务/浇花/积分任务/抽奖/领奖)
5. 安全管家 (日常任务/积分领取)
6. 联通云盘 (电影活动/家乡打卡/海岛逐浪应援/重复清理)
7. 联通阅读 (自动获取书籍/心跳阅读/抽奖/查红包)
8. 联通爱听 (JF积分任务/自动签到/任务完成/积分查询)
9. 沃云手机 (签到/任务/抽奖)
10. 区域专区 (自动识别安徽超级星期五/辽宁福利魔方/新疆/河南/云南执行特有任务)
11. 王卡十周年 (签到/浏览任务/拾光豆抽奖)
12. 11月客户日 (翻牌挑战/分享次数/抽奖)

更新说明:

### 20261123
v1.2.1:
- 优化登录与独立代理，失效凭证自动跳过。
- 更新云盘、云手机、权益超市、农场及积分商城任务。
- 新增王卡周年、个人成长季和11月客户日活动。
- 补齐阅读积分与领奖流程，增加任务去重及121秒上报间隔。
- 代理改为可选：未配置时直连；配置后仅走代理，失效不回退直连。

### 20261001
v1.2.0:
- 更新家乡打卡和云手机活动，新增海岛逐浪应援。
- 完善阅读积分任务，优化云盘查询模式。
- 清理失效活动，优化领奖流程。
- 权益超市：移除已下线的会员中心积分任务，运行时增加下线提示。

### 20260711
v1.1.2:
- 沃云手机：抽奖改用专用活动码，修复抽奖次数恒为0。
- 联通云盘：新增家乡打卡（归属地识别/上传/抽奖/自动清理）。
- 权益超市：移除已下架的浇水任务。
- 联通云盘：移除已下架的乘风活动。

### 20260609
v1.1.1:
- 沃云手机：更新积分抽奖逻辑，兼容商品列表响应并避免重复执行。
- 联通云盘：乘风活动每日重新制作，复用历史作品人脸FID生成芒果视频。
- 联通云盘：自动领取云盘会员试用。
- 联通云盘：优化芒果权益领取后的延迟重试。
- 联通云盘：修复抽奖次数查询与自动抽奖请求头。

配置说明:
1. 账号变量 (chinaUnicomCookie):
   a. Token#AppId (推荐):
      export chinaUnicomCookie="a3e4c1ff2xxxxxxxxx#912d30xxxxxx"
   b. 仅填Token (旧模式):
      export chinaUnicomCookie="a3e4c1ff2xxxxxxxxx"
   c. 仅填手机号 (需已有未过期的本地Token缓存):
      export chinaUnicomCookie="18600000000"
   账号密码登录已失效，请使用有效Token。
   多账号用 & 或 换行 隔开；青龙请在环境变量中填写，不要将 export 行写入脚本。

2. 代理设置 (可选，未配置时直连；配置后无可用代理则跳过，禁止回退直连):
   export UNICOM_PROXY_API="你的代理提取链接" (支持 JSON/TXT 格式，自动识别)
   export UNICOM_PROXY_TYPE="socks5" (可选 http 或 socks5，默认 socks5)
   export UNICOM_PROXY_MAX_FETCH="3" (每账号每次运行最多提取次数，仅本账号在有效期内复用)

3. 特殊功能设置:
   export UNICOM_GRAB_AMOUNT="5"          : (可选) 抢兑面额 (默认5，自动匹配含"5元"或"5话费"的奖品)
   export UNICOM_TEST_MODE="query"        : (可选) 仅查询模式，跳过任务执行只查询资产
   export UNICOM_AH_FRIDAY_AMOUNT="50"    : (可选) 安徽超级星期五抢红包面额 (如50=抢50元红包, 不填则不执行)
   export USE_WX_HOST="1"                : (可选) 助理积分使用已登录微信的桥接服务，默认关闭
   export WX_HOST="192.168.100.1:8001"    : (可选) 微信桥接服务地址，青龙需能访问
   export UNICOM_CUSTOMER_STORY="你的联通使用故事" : (可选) 客户日投稿，不填则跳过，不授权公开发布

定时规则建议 (Cron):
0 58 9,17 * * * (抢兑专用: 需 sign_config.run_grab_coupon=True，建议提前2分钟启动，脚本自动精准等待)
0 58 9 * * 5   (安徽超级星期五: 需设置 UNICOM_AH_FRIDAY_AMOUNT，每周五9:58启动)
0 7,20 * * *   (推荐：每天早晚7点/20点各跑一次，覆盖绝大部分签到任务)

From: YaoHuo8648
Email: zheyizzf@188.com
Update: 2026.11.23
"""
import os
import sys
import json
import time
import random
import re
import hashlib
import hmac
import base64
import logging
import requests
import uuid
import string
from datetime import datetime, timedelta
from threading import Lock
try:
    sys.stdout.reconfigure(encoding='utf-8')
except:
    pass
from urllib.parse import urlparse, parse_qs, urlencode, unquote, quote
from requests.adapters import HTTPAdapter
from requests.packages.urllib3.util.retry import Retry
from Crypto.Cipher import AES, PKCS1_v1_5, PKCS1_OAEP
from Crypto.Hash import SHA256
from Crypto.PublicKey import RSA
from Crypto.Util.Padding import pad, unpad
SCRIPT_VERSION = "v1.2.1"
ONLINE_URL = "https://loginxx.10010.com/mobileService/onLine.htm"
ONLINE_VERSION = "iphone_c@13.0100"
ONLINE_UA = "ChinaUnicom4.x/13.1 (com.chinaunicom.mobilebusiness; build:14; iOS 16.6.0) Alamofire/4.7.3 unicom{version:iphone_c@13.0100}"
# ========================================
# 全局配置 (globalConfig)
# true=开启, false=关闭
# ========================================
globalConfig = {
    # --- 1. 功能总开关 (True=开启, False=关闭) ---
    "enable_sign": True,          # 首页签到 (🔺总开关, 含签到/任务/抢话费券)
    "enable_ttlxj": True,         # 天天领现金
    "enable_ttxc": True,          # 通通乡村
    "enable_ltzf": True,          # 联通祝福
    "enable_woread": False,        # 联通阅读
    "enable_security": True,      # 安全管家
    "enable_ltyp": True,          # 联通云盘
    "enable_kcard": True,         # 王卡十周年
    "enable_customer_day": True,  # 2026年11月客户日
    "enable_market": True,        # 权益超市 (🔺总开关, 必须开启内部功能才能运行)
    "enable_jfmall": True,        # 积分商城 (领取、九宫格及积分抽奖)
    "enable_aiting": True,        # 联通爱听
    "enable_wostore": True,       # 沃云手机
    "enable_regional": True,      # 区域专区
    "enable_notify": True,        # 推送通知

    # --- ✅ 签到区内部细分开关 ---
    "sign_config": {
        "run_grab_coupon": False, # False = 关闭抢话费券 (True=开启抢兑, 需配合 UNICOM_GRAB_AMOUNT 设置面额)
    },

    # --- 🛒 权益超市内部细分开关 (按需修改到这里) ---
    "market_config": {
        "run_task": True,         # False = 关闭做任务(浏览/分享)
        "run_draw": True,         # True  = 开启抽奖
        "run_claim": True,       # True  = 开启自动领奖(建议开启, 不领白不领)
    },

    "jfmall_config": {
        "run_claim": True,
        "run_draw": True,
        "run_points": True,       # 最多 jfPointMax 次，默认3次，每次消耗接口标明的积分
    },

    # --- 🏷️ 区域专区内部细分开关 ---
    "regional_config": {
        "run_ah_friday": True,    # True = 开启安徽超级星期五 (需配合 UNICOM_AH_FRIDAY_AMOUNT 设置面额)
    },

    # --- 2. 设备ID配置 ---
    "refresh_device_id": False,   # False:使用缓存ID, True:强制刷新
}
COMMON_CONSTANTS = {
    "UA": "Dalvik/2.1.0 (Linux; U; Android 12; Mi 10 Pro MIUI/21.11.3);unicom{version:android@11.0802}",
    "MARKET_UA": "Dalvik/2.1.0 (Linux; U; Android 12; Mi 10 Pro MIUI/21.11.3);unicom{version:android@11.0802}",
    "MARKET_H5_UA": "Mozilla/5.0 (Linux; Android 10; MI 8 Build/QKQ1.190828.002; wv) AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 Chrome/143.0.7499.146 Mobile Safari/537.36; unicom{version:android@11.0802,desmobile:0};devicetype{deviceBrand:Xiaomi,deviceModel:MI 8}",
    "APP_VERSION": "android@11.0802",
}
XJ_ACTIVITY_MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
XJ_ACTIVITY_YEAR = os.environ.get("XJ_ACTIVITY_YEAR", str(datetime.now().year))
XJ_ACTIVITY_MONTH = os.environ.get("XJ_ACTIVITY_MONTH", XJ_ACTIVITY_MONTHS[datetime.now().month - 1])
XJ_ACTIVITY_ID = f"{XJ_ACTIVITY_MONTH}{XJ_ACTIVITY_YEAR}Act"
XJ_MONTHLY_DRAW_ATTEMPT_COUNT = max(int(os.environ.get("UNICOM_ATTEMPT_COUNT", "1") or "1"), 1)
XJ_USER_AGENT = os.environ.get(
    "XJ_USER_AGENT",
    "Mozilla/5.0 (iPhone; CPU iPhone OS 16_2 like Mac OS X) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Mobile/15E148 unicom{version:iphone_c@12.0701};ltst;OSVersion/16.2"
)
WOCARE_CONSTANTS = {
	"serviceLife": "wocareMBHServiceLife1",
	"anotherApiKey": "beea1c7edf7c4989b2d3621c4255132f",
	"anotherEncryptionKey": "f4cd4ffeb5554586acf65ba7110534f5",
	"minRetries": "1"
}
WOCARE_ACTIVITIES = [
	{"name": "星座配对", "id": 2},
	{"name": "大转盘", "id": 3},
	{"name": "盲盒抽奖", "id": 4}
]
WOREAD_KEY = "woreadst^&*12345"
YUNNAN_LIFE_BASE_URL = "https://wsm.wx.yn10010.com"
YUNNAN_LIFE_ACT_ID = "47191519589909"
YUNNAN_LIFE_SIGN_SALT = "ltynsh@sd23kjkgj2mbnfa0"
YUNNAN_LIFE_ACCESS_KEY = "ltynsh"
YUNNAN_LIFE_TO_URL = "https://wsm.wx.yn10010.com/micropage/orderPages/newYear/2025newYearsDay?channelId=1001010"
YUNNAN_LIFE_TASKS = [
    {"taskName": "每日签到", "taskCode": "DAILY_SIGN"},
    {"taskName": "浏览年终大回馈,好礼多多", "taskCode": "BROWSE_5TOWNS"},
]
TTXC_BASE_URL = "https://epay.10010.com/cu-ca-game-front"
TTXC_APP_BASE_URL = "https://epay.10010.com/cu-ca-app-front"
TTXC_CHANNEL = "225"
TTXC_REFERER = "https://epay.10010.com/cu-ca-game-web/index.html?channel=qdqp"
TTXC_GARBAGE_WAIT_SECONDS = int(os.environ.get("UNICOM_TTXC_GARBAGE_WAIT", "28") or "28")
TTXC_GROW_MAX_CHARGE_PER_LAND = int(os.environ.get("UNICOM_TTXC_GROW_MAX_CHARGE_PER_LAND", "20") or "20")
TTXC_HARVEST_WAIT_SECONDS = int(os.environ.get("UNICOM_TTXC_HARVEST_WAIT", "3") or "3")
TTXC_NEWBIE_STEPS = ["G01", "G02", "G03", "G03_2", "G04", "G05", "G09", "G10", "G11", "G12"]
GRAB_AMOUNT = os.environ.get("UNICOM_GRAB_AMOUNT", "5")
AH_FRIDAY_AMOUNT = os.environ.get("UNICOM_AH_FRIDAY_AMOUNT", "")
AH_FRIDAY_BASE_URL = "http://123.138.11.116:8080"
AH_FRIDAY_SECKILL_TIMES = int(os.environ.get("UNICOM_AH_FRIDAY_TIMES", "50") or "50")
AH_FRIDAY_INTERVAL = float(os.environ.get("UNICOM_AH_FRIDAY_INTERVAL", "0.3") or "0.3")
WOSTORE_CLOUD_ACTIVITY_CODE = os.environ.get("UNICOM_WOSTORE_ACTIVITY_CODE", "Points_Obtain_2507")
WOSTORE_CLOUD_SIGN_CODE = os.environ.get("UNICOM_WOSTORE_SIGN_CODE", "Points_Sign_2507")
WOSTORE_CLOUD_LOGIN_ACTIVITY_ID = os.environ.get("UNICOM_WOSTORE_LOGIN_ACTIVITY_ID", "HD2026092100322")
WOSTORE_CLOUD_ACTIVITY_CODES = [x.strip() for x in os.environ.get("UNICOM_WOSTORE_ACTIVITY_CODES", WOSTORE_CLOUD_ACTIVITY_CODE).split(",") if x.strip()]
# 云手机抽奖专用活动码 (与任务/签到码不同): activityCode=主抽奖, activityCode2=第二抽奖
WOSTORE_LOTTERY_ACTIVITY_CODES = [x.strip() for x in os.environ.get("UNICOM_WOSTORE_LOTTERY_ACTIVITY_CODES", "HD2026092100322,Lottery_251201").split(",") if x.strip()]
WOSTORE_POINTS_ACT_CODE = os.environ.get("UNICOM_WOSTORE_POINTS_ACT_CODE", "Points_Exchange_2507")
WOSTORE_POINTS_GOODS_ID_10 = os.environ.get("UNICOM_WOSTORE_POINTS_GOODS_ID_10", "2026031010")
WOSTORE_POINTS_GOODS_ID_1 = os.environ.get("UNICOM_WOSTORE_POINTS_GOODS_ID_1", "2026031001")
WOSTORE_POINTS_STOP_PRIZE = os.environ.get("UNICOM_WOSTORE_POINTS_STOP_PRIZE", "7天")
WOSTORE_POINTS_MAX_DRAW = max(int(os.environ.get("UNICOM_WOSTORE_POINTS_MAX_DRAW", "1") or "1"), 0)
# 云盘家乡打卡活动 (上传图片抽奖)
HOMETOWN_ENABLE = os.environ.get("UNICOM_HOMETOWN_ENABLE", "1").strip() not in ("0", "false", "False", "")
HOMETOWN_MOBILE_KEY = os.environ.get("UNICOM_HOMETOWN_MOBILE_KEY", "CBWGjFHjZdhTf7h8")
HOMETOWN_AES_IV = os.environ.get("UNICOM_HOMETOWN_AES_IV", "wNSOYIB1k1DjY5lA")
HOMETOWN_LOTTERY_SECRET = os.environ.get("UNICOM_HOMETOWN_LOTTERY_SECRET", "s8Hf3LqP9xN2vM5bR7tY1wZ4cA6eG0K")
HOMETOWN_OPEN_ACTIVITY_ID = os.environ.get("UNICOM_HOMETOWN_OPEN_ACTIVITY_ID", "MjU=")
HOMETOWN_LOTTERY_ACTIVITY_ID = os.environ.get("UNICOM_HOMETOWN_LOTTERY_ACTIVITY_ID", "Mzg=")
ISLAND_ACTIVITY_ID = "NDA="
HOMETOWN_MATERIAL_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "unicom_hometown_material.jpg")
# 家乡打卡上传素材: 服务端不校验内容/大小, 内置最小合法 JPEG (1x1 白点) 即可通过
HOMETOWN_MATERIAL_BYTES = base64.b64decode(
    "/9j/4AAQSkZJRgABAQEAYABgAAD/2wBDAP//////////////////////////////////////"
    "////////////////////////////////////////////////////wgALCAABAAEBAREA/8QA"
    "FBABAAAAAAAAAAAAAAAAAAAAAP/aAAgBAQABPxD/2Q=="
)
WOSTORE_CLOUD_TIMEOUT = int(os.environ.get("UNICOM_WOSTORE_TIMEOUT", "15") or "15")
WOSTORE_CLOUD_RETRIES = int(os.environ.get("UNICOM_WOSTORE_RETRIES", "3") or "3")
UNICOM_TOKEN_CACHE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "unicom_token_cache.json")
LOGIN_PUB_KEY = """-----BEGIN PUBLIC KEY-----
MIGfMA0GCSqGSIb3DQEBAQUAA4GNADCBiQKBgQDc+CZK9bBA9IU+gZUOc6FUGu7yO9WpTNB0PzmgFBh96Mg1WrovD1oqZ+eIF4LjvxKXGOdI79JRdve9NPhQo07+uqGQgE4imwNnRx7PFtCRryiIEcUoavuNtuRVoBAm6qdB0SrctgaqGfLgKvZHOnwTjyNqjBUxzMeQlEC2czEMSwIDAQAB
-----END PUBLIC KEY-----"""

def mask_str(s):
    try:
        s = str(s)
        if len(s) == 11 and s.isdigit():
            return s[:3] + "****" + s[7:]
        elif s.startswith("enc_"):
            return s
        elif len(s) > 11:
            return s[:6] + "******" + s[-6:]
        return s
    except:
        return s


def safe_int(value, default=0):
    try:
        return int(str(value).strip())
    except Exception:
        return default

def pretty_json(data):
    try:
        return json.dumps(data, ensure_ascii=False, indent=2, default=str)
    except Exception:
        return str(data)

def response_summary(data):
    if not isinstance(data, dict):
        return str(data)
    meta = data.get("meta")
    source = meta if isinstance(meta, dict) else data
    code = source.get("code") or source.get("resultCode") or source.get("rsp_code")
    msg = source.get("message") or source.get("msg") or source.get("dsc") or source.get("desc") or source.get("resultMsg") or source.get("rsp_desc")
    if msg:
        return str(msg)
    if code:
        return "接口返回异常"
    return "接口返回异常"

class FailoverSession:
    """包装 requests.Session，自动为所有请求添加代理故障转移"""
    RETRIABLE_KEYWORDS = ("Max retries exceeded", "timed out", "connection", "SOCKS", "ProxyError", "ConnectionError", "SSLError", "SSLEOF")

    def __init__(self, session, owner):
        self._session = session
        self._owner = owner  # UserService 实例引用

    def __getattr__(self, name):
        return getattr(self._session, name)

    def _should_failover(self, err_msg):
        if not os.environ.get("UNICOM_PROXY_API", "").strip():
            return False
        err_lower = err_msg.lower()
        return any(kw.lower() in err_lower for kw in self.RETRIABLE_KEYWORDS)

    def _has_streaming_payload(self, kwargs):
        if kwargs.get("files"):
            return True
        data = kwargs.get("data")
        return hasattr(data, "read")

    def request(self, method, url, *, allow_replay=True, **kwargs):
        if not self._owner.configure_proxy():
            raise requests.exceptions.ProxyError('账号没有可用的独立代理，禁止直连')
        self._session.trust_env = False
        proxies = dict(self._owner.session.proxies)
        self._session.proxies.clear()
        self._session.proxies.update(proxies)
        kwargs['proxies'] = proxies
        try:
            return self._session.request(method, url, **kwargs)
        except Exception as e:
            if self._should_failover(str(e)) or (os.environ.get("UNICOM_PROXY_API", "").strip() and isinstance(e, requests.exceptions.RequestException)):
                self._owner.log(f"⚠️ [自动故障转移] {url} 请求异常: {e}")
                if not allow_replay:
                    return None
                if not self._owner.failover_proxy():
                    return None
                if self._has_streaming_payload(kwargs):
                    raise
                try:
                    kwargs['proxies'] = dict(self._owner.session.proxies)
                    return self._session.request(method, url, **kwargs)
                except Exception as retry_err:
                    self._owner.log(f"⚠️ [自动故障转移] {url} 重试仍异常: {retry_err}")
                    return None
            raise

    def get(self, url, **kwargs):
        return self.request("GET", url, **kwargs)

    def post(self, url, **kwargs):
        return self.request("POST", url, **kwargs)

    def head(self, url, **kwargs):
        kwargs.setdefault('allow_redirects', False)
        return self.request('HEAD', url, **kwargs)

class UserService:
    wocare_available = True
    _proxy_lock = Lock()
    _proxy_owners = {}
    _wx_openid_map = None

    def __init__(self, index, config_str):
        self.index = index
        self.valid = False
        self.login_error = ""
        self.login_token_invalid = False
        self.notify_logs = []
        self._proxy_cache = None
        self._proxy_fetch_count = 0
        self._proxy_last_failure = 0
        self._proxy_expires = 0
        raw_session = requests.Session()
        raw_session.trust_env = False
        import socket

        class SourceAddressAdapter(HTTPAdapter):

            def init_poolmanager(self, connections, maxsize, block=False, **pool_kwargs):
                pool_kwargs['source_address'] = ('0.0.0.0', 0)
                super(SourceAddressAdapter, self).init_poolmanager(connections, maxsize, block, **pool_kwargs)

            def get_connection(self, url, proxies=None):
                return super(SourceAddressAdapter, self).get_connection(url, proxies)
        retries = Retry(total=3, backoff_factor=1, status_forcelist=[500, 502, 503, 504])
        adapter = SourceAddressAdapter(max_retries=retries)
        raw_session.mount('http://', adapter)
        raw_session.mount('https://', adapter)
        raw_session.headers.update({
            "User-Agent": COMMON_CONSTANTS["UA"],
            "Connection": "keep-alive"
        })
        raw_session.verify = False
        import urllib3
        urllib3.disable_warnings()
        self.session = FailoverSession(raw_session, self)
        self.account_mobile = ""
        self.mobile = ""
        self.account_password = ""
        self.token_online = ""
        self.token_refresh = ""
        self.cookie = ""
        self.appId = ""
        self.city_info = []
        self.last_read_submission_time = 0
        if globalConfig.get("refresh_device_id", False):
            self.uuid = str(uuid.uuid4()).replace('-', '')
        else:
            self.uuid = os.environ.get("chinaUnicomUuid") or str(uuid.uuid4()).replace('-', '')
        self.unicomTokenId = self.random_string(32)
        self.tokenId_cookie = "chinaunicom-" + self.random_string(32, string.ascii_uppercase + string.digits)
        self.ecs_token = ""
        self.rptId = ""
        self.ttxc_newbie_list = None
        self.ttxc_nick_name = ""
        self.sec_ai_share_key = ""
        self.sec_share_task_code = ""
        self.sec_share_task_name = "联通助理-分享AI助手对话"
        self.sec_pending_claim_tasks = {}
        self.init_account(config_str)

    def _parse_proxy_response(self, text):
        """解析代理API响应，支持JSON和文本格式，提取ip/port/user/pass"""
        text = text.strip()

        def extract(d):
            if not d or not d.get('ip') or not d.get('port'):
                return None
            return {
                'ip': str(d['ip']),
                'port': int(d['port']),
                'user': str(d.get('account') or d.get('user') or ''),
                'pass': str(d.get('password') or d.get('pass') or '')
            }
        try:
            json_start = text.find('{')
            json_end = text.rfind('}')
            if json_start != -1 and json_end != -1:
                data = json.loads(text[json_start:json_end + 1])
                if data.get('ip') and data.get('port'):
                    return extract(data)
                if data.get('data'):
                    inner = data['data']
                    if isinstance(inner, dict) and inner.get('list') and isinstance(inner['list'], list) and len(inner['list']) > 0:
                        return extract(inner['list'][0])
                    if isinstance(inner, list) and len(inner) > 0:
                        return extract(inner[0])
                    if isinstance(inner, dict) and inner.get('ip'):
                        return extract(inner)
                if data.get('result') and isinstance(data['result'], dict) and data['result'].get('ip'):
                    return extract(data['result'])
        except:
            pass
        m = re.fullmatch(r'(\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3})[:\s\t]+(\d{1,5})(?:\s+(\S+)\s+(\S+))?', text.strip().splitlines()[0] if text.strip() else '')
        if m:
            return {'ip': m.group(1), 'port': int(m.group(2)), 'user': m.group(3) or '', 'pass': m.group(4) or ''}
        return None

    def configure_proxy(self):
        proxy_api = os.environ.get("UNICOM_PROXY_API", "").strip()
        if not proxy_api:
            self.session.proxies.clear()
            self.session._session.trust_env = False
            return True
        proxy_type = os.environ.get("UNICOM_PROXY_TYPE", "socks5").lower()
        if proxy_type == 'socks5':
            proxy_type = 'socks5h'
        cache_key = (proxy_api, proxy_type)
        with UserService._proxy_lock:
            cached = self._proxy_cache
            if cached and cached['key'] == cache_key and cached['expires'] > time.time():
                self.session.proxies.clear()
                self.session.proxies.update(cached['proxies'])
                self._proxy_expires = cached['expires']
                self.session._session.trust_env = False
                return True
            budget = max(1, safe_int(os.environ.get('UNICOM_PROXY_MAX_FETCH', '3'), 3))
            if self._proxy_fetch_count >= budget or time.time() - self._proxy_last_failure < 30:
                self.log("本账号代理提取已达上限或处于失败冷却期，禁止直连")
                return False
            while self._proxy_fetch_count < budget:
                self._proxy_fetch_count += 1
                fetched_at = time.time()
                try:
                    res = requests.get(proxy_api, timeout=10)
                    if res.status_code != 200:
                        raise ValueError(f'HTTP {res.status_code}')
                    info = self._parse_proxy_response(res.text)
                    if not info:
                        raise ValueError('代理响应没有可用IP')
                    owner = UserService._proxy_owners.get(info['ip'])
                    if owner is not None and owner is not self:
                        self.log(f"代理IP {info['ip']} 已分配其他账号，拒绝共用")
                        continue
                    auth = f"{quote(info['user'], safe='')}:{quote(info['pass'], safe='')}@" if info['user'] and info['pass'] else ''
                    proxy_url = f"{proxy_type}://{auth}{info['ip']}:{info['port']}"
                    proxies = {'http': proxy_url, 'https': proxy_url}
                    probe = requests.get('https://loginxx.10010.com/mobileService/business/get/getCity', proxies=proxies, timeout=8)
                    if probe.status_code >= 500 or probe.status_code == 407:
                        raise ValueError(f'代理检测HTTP {probe.status_code}')
                    minutes = safe_int(parse_qs(urlparse(proxy_api).query).get('minute', ['1'])[0], 1)
                    ttl = max(1, minutes * 60 - 15)
                    UserService._proxy_owners[info['ip']] = self
                    self._proxy_cache = {'key': cache_key, 'proxies': proxies, 'expires': fetched_at + ttl}
                    self.session.proxies.clear()
                    self.session.proxies.update(proxies)
                    self._proxy_expires = self._proxy_cache['expires']
                    self.session._session.trust_env = False
                    self.log(f"独立代理可用: {info['ip']}:{info['port']}，仅本账号复用；本账号已提取{self._proxy_fetch_count}/{budget}")
                    return True
                except Exception as e:
                    self._proxy_last_failure = time.time()
                    self.log(f"代理获取或检测失败: {type(e).__name__}，本账号进入30秒冷却，禁止直连")
                    return False
            self.log('独立代理提取达到本账号上限，禁止直连')
            return False

    def failover_proxy(self):
        proxy_api = os.environ.get("UNICOM_PROXY_API", "").strip()
        if not proxy_api:
            return False
        if not self._proxy_cache or self._proxy_expires <= time.time():
            return self.configure_proxy()
        self.log("⚠️ [故障转移] 检测到网络不稳定，正在检查当前代理是否存活...")
        try:
            response = requests.get("https://loginxx.10010.com/mobileService/business/get/getCity", proxies=self.session.proxies, timeout=8)
            if response.status_code >= 500 or response.status_code == 407:
                raise ValueError(f'HTTP {response.status_code}')
            self.log("✅ [故障转移] 经测试当前IP仍有效，继续复用，暂不提取新IP。")
            time.sleep(1)
            return True
        except Exception as e:
            self.log(f"❌ [故障转移] 当前代理检测失败 ({type(e).__name__})，准备更换新IP...")
        with UserService._proxy_lock:
            self._proxy_cache = None
            self._proxy_expires = 0
        return self.configure_proxy()

    def init_account(self, config_str):
        parts = config_str.split('#')
        if len(parts) >= 2 and len(parts[0]) == 11 and parts[0].isdigit() and len(parts[1]) < 50:
             self.account_mobile = parts[0]
             self.account_password = parts[1]
        else:
            self.token_online = parts[0].strip()
            if len(self.token_online) == 11 and self.token_online.isdigit():
                self.account_mobile = self.token_online
                self.token_online = "" # Reset, allow load_token_from_cache to fill it
                self.log(f"识别到纯手机号模式: {mask_str(self.account_mobile)}")
            if len(parts) > 1:
                 self.appId = parts[1].strip()
            if len(parts) > 2 and parts[2]:
                potential_mobile = parts[2].strip()
                if potential_mobile.isdigit() and len(potential_mobile)==11:
                    self.account_mobile = potential_mobile
        self.unicomTokenId = str(uuid.uuid4()).replace('-', '') # simplified
        self.tokenId_cookie = "chinaunicom-" + str(uuid.uuid4()).replace('-', '').upper() # simplified
        self.cookie_string = f"TOKENID_COOKIE={self.tokenId_cookie}; UNICOM_TOKENID={self.unicomTokenId}; sdkuuid={self.unicomTokenId}"
        self.update_session_cookies()

    def update_session_cookies(self):
        if self.cookie_string:
            cookies = {}
            for item in self.cookie_string.split(';'):
                if '=' in item:
                    k, v = item.split('=', 1)
                    cookies[k.strip()] = v.strip()
            self.session.cookies.update(cookies)
        extra_cookies = {}
        if self.token_online:
            extra_cookies['token_online'] = self.token_online
        if self.appId:
            extra_cookies['appId'] = self.appId
        if extra_cookies:
            self.session.cookies.update(extra_cookies)

    def log(self, msg, notify=False):
        prefix = f"账号[{self.index}]"
        full_msg = f"{prefix}{msg}"
        log_line = f"[{datetime.now().strftime('%H:%M:%S')}] {full_msg}"
        print(log_line)
        if notify:
            self.notify_logs.append(str(msg))

    def request_direct(self, method, url, **kwargs):
        return self.session.request(method, url, **kwargs)

    def rsa_encrypt(self, val):
        self.log(f"正在进行 RSA 加密...")
        try:
             random_str = ''.join(str(random.randint(0, 9)) for _ in range(6))
             text = str(val) + random_str
             data = text.encode('utf-8')
             key_pem = LOGIN_PUB_KEY.encode()
             recipient_key = RSA.import_key(key_pem)
             cipher_rsa = PKCS1_v1_5.new(recipient_key)
             enc_data = cipher_rsa.encrypt(data)
             return base64.b64encode(enc_data).decode('utf-8')
        except Exception as e:
            self.log(f"RSA加密失败: {str(e)}")
            return ""

    def generate_appid(self):

        def rnd(): return str(random.randint(0, 9))
        return (f"{rnd()}f{rnd()}af"
                f"{rnd()}{rnd()}ad"
                f"{rnd()}912d306b5053abf90c7ebbb695887bc"
                f"870ae0706d573c348539c26c5c0a878641fcc0d3e90acb9be1e6ef858a"
                f"59af546f3c826988332376b7d18c8ea2398ee3a9c3db947e2471d32a49") + rnd() + rnd()

    def unicom_login(self):
        self.log("账号密码登录已失效，请使用 Token#AppId 或纯手机号本地缓存")
        return False

    def request(self, method, url, **kwargs):
        try:
            current_cookies = self.session.cookies.get_dict()
            if self.cookie_string:
                for item in self.cookie_string.split(';'):
                    if '=' in item:
                        k, v = item.split('=', 1)
                        current_cookies[k.strip()] = v.strip()
            cookie_header = "; ".join([f"{k}={v}" for k, v in current_cookies.items()])
            if cookie_header:
                if 'headers' not in kwargs:
                    kwargs['headers'] = {}
                kwargs['headers']['Cookie'] = cookie_header
            timeout = kwargs.get('timeout', 10)
            if 'timeout' in kwargs: del kwargs['timeout']
            response = self.session.request(method, url, timeout=timeout, **kwargs)
            if response is None:
                self.log(f"请求 {url} 无响应")
                return None
            if response.status_code >= 400:
                self.log(f"请求 {url} 返回状态码 {response.status_code}")
            return response
        except Exception as e:
            self.log(f"请求 {url} 异常: {str(e)}")
            return None

    def ensure_login(self, max_attempts=3):
        for attempt in range(1, max_attempts + 1):
            if attempt > 1:
                self.log(f"🔄 登录重试 {attempt}/{max_attempts}")
            if not self.token_online and self.account_mobile:
                self.load_token_from_cache()
            if self.token_online and self.onLine():
                self.save_token_to_cache()
                return True
            if self.login_token_invalid:
                return False
            if not self.token_online:
                if self.account_password:
                    self.log("账号密码登录已失效，未找到可用 Token，跳过")
                return False
            if attempt < max_attempts:
                time.sleep(2)
        return False

    def load_token_from_cache(self):
        if not self.account_mobile:
            return False
        if not os.path.exists(UNICOM_TOKEN_CACHE_PATH):
            return False
        try:
            with open(UNICOM_TOKEN_CACHE_PATH, 'r', encoding='utf-8') as f:
                cache = json.load(f)
            user_cache = cache.get(self.account_mobile)
            if user_cache and user_cache.get('token_online'):
                if (datetime.now().timestamp() * 1000) - user_cache.get('timestamp', 0) < 12 * 60 * 60 * 1000:
                    self.token_online = user_cache['token_online']
                    self.appId = user_cache.get('appId', self.appId)
                    self.city_info = user_cache.get('city_info', [])
                    self.update_session_cookies()
                    self.log(f"♻️ [缓存复用] 成功加载本地 Token ({user_cache.get('time')})")
                    return True
        except Exception as e:
            pass
        return False

    def save_token_to_cache(self):
        if not self.account_mobile:
            return
        cache = {}
        if os.path.exists(UNICOM_TOKEN_CACHE_PATH):
             try:
                with open(UNICOM_TOKEN_CACHE_PATH, 'r', encoding='utf-8') as f:
                    cache = json.load(f)
             except: pass
        now = datetime.now()
        cache[self.account_mobile] = {
            "token_online": self.token_online,
            "appId": self.appId,
            "city_info": getattr(self, 'city_info', []),
            "cookieString": "",
            "timestamp": int(now.timestamp() * 1000),
            "time": now.strftime('%Y-%m-%d %H:%M:%S')
        }
        try:
            with open(UNICOM_TOKEN_CACHE_PATH, 'w', encoding='utf-8') as f:
                json.dump(cache, f, indent=2, ensure_ascii=False)
            self.log("💾 [缓存保存] Token 已写入本地文件")
        except Exception as e:
            self.log(f"❌ 保存缓存失败: {str(e)}")

    def get_city_info(self):
        try:
            url = "https://m.client.10010.com/mobileService/business/get/getCity"
            res = self.session.post(url, data={}, timeout=10).json()
            if res.get('code') == '200' and res.get('list'):
                 self.city_info = res.get('list')
                 return True
            return False
        except:
            return False

    def queryRemain(self):
        try:
            if not self.ecs_token:
                if not self.onLine():
                    self.log("❌ 无法获取 ecs_token，跳过查询")
                    return
            self.log("==== 资产查询 ====")
            self.log("正在查询套餐余量...")
            url = "https://m.client.10010.com/servicequerybusiness/balancenew/accountBalancenew.htm"
            headers = {
                "User-Agent": COMMON_CONSTANTS["MARKET_UA"],
                "Cookie": f"ecs_token={self.ecs_token}"
            }
            res = self.request("get", url, headers=headers)
            if not res: return
            result = res.json()
            if result.get('code') == '0000':
                current_balance = "0.00"
                real_time_fee = "0.00"
                if result.get('curntbalancecust'):
                    current_balance = str(result['curntbalancecust'])
                if result.get('realfeecust'):
                    real_time_fee = str(result['realfeecust'])
                self.log(f"💰 [资产-话费] 当前余额: {current_balance}元, 实时话费: {real_time_fee}元", notify=True)
                pkg_list = result.get('realTimeFeeSpecialFlagThree', [])
                if pkg_list and isinstance(pkg_list, list):
                    self.log(f"    📋 [套餐详情]:", notify=True)
                    for item in pkg_list:
                        sub_items = item.get('subItems', [])
                        if sub_items:
                            for sub in sub_items:
                                bill = sub.get('bill', {})
                                if bill:
                                    name = bill.get('integrateitem', '未知项')
                                    fee = bill.get('realfee', '0.00')
                                    self.log(f"       - {name}: {fee}元", notify=True)
            else:
                msg = result.get('desc') or result.get('msg') or "未知错误"
                self.log(f"套餐余量查询失败: {msg}")
        except Exception as e:
            self.log(f"queryRemain 异常: {str(e)}")

    def onLine(self):
        self.valid = False
        self.login_token_invalid = False
        if not self.token_online:
             self.log("❌ 缺少 token_online，无法执行 onLine")
             return False
        try:
            url = ONLINE_URL
            data = {
                'isFirstInstall': '1',
                'netWay': 'Wifi',
                'version': ONLINE_VERSION,
                'token_online': self.token_online,
                'provinceChanel': 'general',
                'deviceModel': 'iPhone',
                'step': 'dingshi',
                'reqtime': int(time.time() * 1000)
            }
            if self.appId:
                data['appId'] = self.appId
            res = self.request('post', url, data=data, headers={'User-Agent': ONLINE_UA})
            if not res: return False
            result = json.loads(res.content)
            code = result.get('code')
            if str(code) in ('0', '200'):
                self.valid = True
                candidates = [result.get('desmobile', '')]
                candidates.extend(item.get('num', '') for item in result.get('list', []) if isinstance(item, dict))
                candidates.extend(c.value for c in res.cookies if c.name in ('u_account', 'c_mobile'))
                desmobile = next((self.decode_online_phone(v) for v in candidates if self.decode_online_phone(v)), '')
                if len(desmobile) == 11 and desmobile.isdigit():
                    self.account_mobile = desmobile
                    self.mobile = desmobile
                elif desmobile.startswith("enc_"):
                     if not self.account_mobile:
                          self.log("⚠️ 注意: 服务端返回了加密手机号且未配置本地手机号")
                self.log("登录成功")
                self.city_info = result.get('list', [])
                self.ecs_token = result.get('ecs_token')
                self.t3_token = result.get('t3_token', '')
                self.private_token = result.get('private_token', '')
                self.token_online = result.get('token_online') or self.token_online
                self.token_refresh = result.get('token_refresh') or self.token_refresh
                self.update_session_cookies()
                return True
            else:
                self.login_error = response_summary(result)
                self.login_token_invalid = any(word in self.login_error for word in ('凭证已失效', '重新登录', 'token已失效'))
                self.log(f"登录失败[{code}]: {self.login_error}")
                return False
        except Exception as e:
            self.log(f"onLine 异常: {str(e)}")
            return False

    @staticmethod
    def decode_online_phone(value):
        value = str(value or '').strip()
        if value.lower().startswith('enc_'):
            try:
                cipher = AES.new(bytes.fromhex('89a3e9f728b84385b76479d1e6918502'), AES.MODE_CBC,
                                 bytes.fromhex('577a14314c6d4760b645694e1aa2580a'))
                value = unpad(cipher.decrypt(bytes.fromhex(value[4:])), 16).decode('utf8')
            except (ValueError, UnicodeError):
                return ''
        return value if len(value) == 11 and value.isdigit() else ''

    def gettaskip(self):
        orderId = self.random_string(32).upper()
        try:
            url = "https://m.client.10010.com/taskcallback/topstories/gettaskip"
            data = {
                "mobile": self.account_mobile,
                "orderId": orderId
            }
            self.request("post", url, data=data)
        except Exception as e:
            pass
        return orderId

    def sign_getContinuous(self, is_query_only=False):
        try:
            url = "https://activity.10010.com/sixPalaceGridTurntableLottery/signin/getContinuous"
            params = {
                "taskId": "",
                "channel": "wode",
                "imei": self.uuid
            }
            res = self.request("get", url, params=params)
            if not res: return
            result = res.json()
            code = result.get('code')
            if code == "0000":
                todayIsSignIn = result.get('data', {}).get('todayIsSignIn', 'n')
                self.log(f"签到区今天{'已' if todayIsSignIn == 'y' else '未'}签到", notify=True)
                if todayIsSignIn == 'y':
                    pass
                else:
                    if not is_query_only:
                        time.sleep(1)
                        self.sign_daySign()
                    else:
                        self.log("签到区: [查询模式] 跳过自动打卡")
            else:
                self.log(f"签到区查询签到状态失败[{code}]: {result.get('desc', '')}")
        except Exception as e:
            self.log(f"sign_getContinuous 异常: {str(e)}")

    def sign_daySign(self):
        try:
            url = "https://activity.10010.com/sixPalaceGridTurntableLottery/signin/daySign"
            res = self.request("post", url, data={})
            if not res: return
            result = res.json()
            code = result.get('code')
            if code == "0000":
                data = result.get('data', {})
                msg = f"签到区签到成功: [{data.get('statusDesc', '')}]{data.get('redSignMessage', '')}"
                self.log(msg)
            elif code == "0002" and "已经签到" in result.get('desc', ''):
                self.log("签到区签到成功: 今日已完成签到！")
            else:
                self.log(f"签到区签到失败[{code}]: {result.get('desc', '')}")
        except Exception as e:
            self.log(f"sign_daySign 异常: {str(e)}")

    def sign_getTelephone(self, is_initial=False, silent=False):
        try:
            url = "https://act.10010.com/SigninApp/convert/getTelephone"
            res = self.request("post", url, data={})
            if not res: return None
            result = res.json()
            status = result.get('status')
            if status == "0000" and result.get('data'):
                tel_val = result['data'].get('telephone', 0)
                try:
                    current_amount = float(tel_val)
                except:
                    current_amount = 0.0
                if silent:
                    return current_amount
                if is_initial:
                    msg = f"签到区-话费红包: 运行前总额 {current_amount:.2f}元"
                    self.sign_initial_amount = current_amount
                else:
                    if hasattr(self, 'sign_initial_amount'):
                        increase = current_amount - self.sign_initial_amount
                        self.log(f"签到区-话费红包: 本次运行增加 {increase:.2f}元", notify=True)
                    msg = f"签到区-话费红包: 总额 {current_amount:.2f}元"
                    exp_val = result['data'].get('needexpNumber', 0)
                    try:
                        exp_num = float(exp_val)
                    except:
                        exp_num = 0.0
                    if exp_num > 0:
                        msg += f"，其中 {result['data'].get('needexpNumber', '0')}元 将于 {result['data'].get('month', '')}月底到期"
                self.log(msg, notify=not is_initial)
                return current_amount
            else:
                if not silent:
                    self.log(f"签到区查询话费红包失败[{status}]: {result.get('msg', '')}")
                return None
        except Exception as e:
            if not silent:
                self.log(f"sign_getTelephone 异常: {str(e)}")
            return None

    def sign_getTaskList(self):
        try:
            url = "https://activity.10010.com/sixPalaceGridTurntableLottery/task/taskList"
            headers = {"Referer": "https://img.client.10010.com/"}
            for i in range(30):
                res = self.request("get", url, params={"type": "2"}, headers=headers, timeout=10)
                if not res: return
                result = res.json()
                code = result.get('code')
                if code == "0329" or "火爆" in result.get('desc', ''):
                    self.log("签到区: 系统繁忙(0329)，停止后续尝试")
                    break
                if code != "0000":
                    self.log(f"签到区-任务中心: 获取任务列表失败[{code}]: {result.get('desc', '')}")
                    return
                tag_list = result.get('data', {}).get('tagList', []) or []
                task_list = result.get('data', {}).get('taskList', []) or []
                all_tasks = task_list + [t for tag in tag_list for t in tag.get('taskDTOList', [])]
                all_tasks = [t for t in all_tasks if t]
                if not all_tasks:
                    if i == 0: self.log("签到区-任务中心: 当前无任何任务。")
                    break
                do_task = next((t for t in all_tasks if t.get('taskState') == '1' and t.get('taskType') == '5'), None)
                if do_task:
                    self.log(f"签到区-任务中心: 开始执行任务 [{do_task.get('taskName')}]")
                    self.sign_doTaskFromList(do_task)
                    time.sleep(3)
                    continue
                claim_task = next((t for t in all_tasks if t.get('taskState') == '0'), None)
                if claim_task:
                    self.log(f"签到区-任务中心: 发现可领取奖励的任务 [{claim_task.get('taskName')}]")
                    self.sign_getTaskReward(claim_task.get('id'))
                    time.sleep(2)
                    continue
                if i == 0:
                    self.log("签到区-任务中心: 没有可执行或可领取的任务。")
                else:
                    self.log("签到区-任务中心: 所有任务处理完毕。")
                break
        except Exception as e:
            self.log(f"sign_getTaskList 异常: {str(e)}")

    def sign_doTaskFromList(self, task):
        try:
            if task.get('url') and task['url'] != '1' and task['url'].startswith('http'):
                 self.request("get", task['url'], headers={"Referer": "https://img.client.10010.com/"})
                 self.log(f"签到区-任务中心: 浏览页面 [{task.get('taskName')}]")
                 time.sleep(random.uniform(5, 7))
            orderId = self.gettaskip()
            url = "https://activity.10010.com/sixPalaceGridTurntableLottery/task/completeTask"
            params = {
                "taskId": task.get('id'),
                "orderId": orderId,
                "systemCode": "QDQD"
            }
            res = self.request("get", url, params=params)
            if not res: return
            result = res.json()
            code = result.get('code')
            if code == "0000":
                self.log(f"签到区-任务中心: ✅ 任务 [{task.get('taskName')}] 已完成")
            else:
                self.log(f"签到区-任务中心: ❌ 任务 [{task.get('taskName')}] 完成失败[{code}]: {result.get('desc', '未知错误')}")
        except Exception as e:
             self.log(f"sign_doTaskFromList 异常: {str(e)}")

    def sign_getTaskReward(self, task_id):
        try:
            url = "https://activity.10010.com/sixPalaceGridTurntableLottery/task/getTaskReward"
            res = self.request("get", url, params={"taskId": task_id})
            if not res: return
            result = res.json()
            code = result.get('code')
            if code == "0000":
                data = result.get('data', {})
                if data.get('code') == '0000':
                    self.log(f"签到区-领取奖励: [{data.get('prizeName', '')}] {data.get('prizeNameRed', '')}")
                else:
                    self.log(f"签到区-领取奖励失败[{data.get('code')}]: {result.get('desc') or data.get('desc')}")
            else:
                self.log(f"签到区-领取奖励失败[{code}]: {result.get('desc', '')}")
        except Exception as e:
            self.log(f"sign_getTaskReward 异常: {str(e)}")

    def sign_month_sign_gift(self, is_query_only=False):
        try:
            url = "https://activity.10010.com/sixPalaceGridTurntableLottery/floor/getMonthSign"
            headers = {"Referer": "https://img.client.10010.com/"}
            res = self.request("get", url, headers=headers, timeout=10)
            if not res: return
            result = res.json()
            code = result.get('code')
            if code != "0000":
                self.log(f"签到区-月签有礼: 查询失败[{code}]: {result.get('desc', '')}")
                return
            task_list = result.get('data', {}).get('taskList', []) or []
            if not task_list:
                self.log("签到区-月签有礼: 暂无月签任务")
                return
            claim_tasks = [
                t for t in task_list
                if str(t.get('taskStatus')) == "1" and t.get('taskId') and t.get('id')
            ]
            claimed_count = sum(1 for t in task_list if str(t.get('taskStatus')) == "2")
            if is_query_only:
                self.log(f"签到区-月签有礼: 可领取 {len(claim_tasks)} 个，已领取 {claimed_count} 个")
                return
            if not claim_tasks:
                self.log(f"签到区-月签有礼: 暂无可领取奖励，已领取 {claimed_count}/{len(task_list)}")
                return
            for task in claim_tasks:
                self.sign_get_month_sign_reward(task)
                time.sleep(1)
        except Exception as e:
            self.log(f"sign_month_sign_gift 异常: {str(e)}")

    def sign_get_month_sign_reward(self, task):
        task_name = task.get('taskName') or "月签奖励"
        try:
            url = "https://activity.10010.com/sixPalaceGridTurntableLottery/task/getTaskReward"
            params = {
                "taskId": task.get('taskId'),
                "taskType": "30",
                "id": task.get('id')
            }
            headers = {"Referer": "https://img.client.10010.com/"}
            res = self.request("get", url, params=params, headers=headers, timeout=10)
            if not res: return
            result = res.json()
            code = result.get('code')
            data = result.get('data', {}) or {}
            if code == "0000" and data.get('code') == "0000":
                prize_name = data.get('prizeName', '')
                prize_red = data.get('prizeNameRed', '')
                reward = f"[{prize_name}] {prize_red}".strip() if prize_name or prize_red else data.get('statusDesc', '领取成功')
                self.log(f"签到区-月签有礼: [{task_name}] {reward}", notify=True)
                return
            msg = data.get('desc') or result.get('desc') or result.get('msg') or "未知错误"
            self.log(f"签到区-月签有礼: [{task_name}] 领取失败[{data.get('code') or code}]: {msg}")
        except Exception as e:
            self.log(f"sign_get_month_sign_reward 异常: {str(e)}")

    def sign_grabCoupon(self):
        sc = globalConfig.get("sign_config", {})
        if not sc.get("run_grab_coupon", False):
             return
        self.log(f"⚔️ [抢兑阶段] 正在检查目标: {GRAB_AMOUNT}元 话费券...")
        candidates = []
        try:
            url = "https://act.10010.com/SigninApp/new_convert/prizeList"
            headers = {"Origin": "https://img.client.10010.com"}
            res = self.request("post", url, headers=headers)
            if res:
                list_res = res.json()
                if list_res.get('status') == "0000":
                    details = list_res.get('data', {}).get('datails', {})
                    tab_items = details.get('tabItems', [])
                    self.log(f"📋 [调试] 共获取到 {len(tab_items)} 个场次数据")
                    for tab in tab_items:
                        products = tab.get('timeLimitQuanListData', [])
                        round_time_str = tab.get('time', '')
                        round_date = None
                        try:
                            if round_time_str and ":" in round_time_str:
                                now = datetime.now()
                                date_str = now.strftime('%Y/%m/%d')
                                full_time_str = f"{date_str} {round_time_str}"
                                if len(round_time_str) <= 8:
                                    round_date = datetime.strptime(full_time_str, "%Y/%m/%d %H:%M")
                                else:
                                    round_date = datetime.strptime(round_time_str, "%Y-%m-%d %H:%M:%S")
                        except:
                            pass
                        for item in products:
                            p_name = item.get('product_name', '')
                            if str(GRAB_AMOUNT) in p_name and ("元" in p_name or "话费" in p_name):
                                 self.log(f"      ✅ 发现目标: {p_name} (ID: {item.get('product_id')})")
                                 candidates.append({
                                     "id": item.get('product_id'),
                                     "name": p_name,
                                     "typeCode": item.get('type_code') or '0',
                                     "timeStr": round_time_str,
                                     "startTime": round_date,
                                     "itemData": item
                                 })
        except Exception as e:
            self.log(f"❌ 获取奖品列表失败: {str(e)}")
        if not candidates:
            self.log(f"⚠️ 未在任何场次中匹配到名为 '{GRAB_AMOUNT}元' 的奖品。")
            return
        now = datetime.now()
        best_candidate = None
        min_diff = float('inf')
        for cand in candidates:
            start_time = cand['startTime']
            if not start_time: continue
            diff = (start_time - now).total_seconds()
            score = 0
            if diff > 0:
                score = diff
            elif diff > -600:
                score = abs(diff) + 10000
            else:
                score = abs(diff) + 90000
            if score < min_diff:
                min_diff = score
                best_candidate = cand
        if not best_candidate:
            best_candidate = candidates[0]
        self.log(f"🎯 最终锁定场次: [{best_candidate['timeStr']}] {best_candidate['name']}")
        if best_candidate['startTime']:
            start_time = best_candidate['startTime']
            wait_seconds = (start_time - datetime.now()).total_seconds()
            if wait_seconds > 0:
                if wait_seconds > 300:
                    self.log(f"⏳ 距离开抢还有 {wait_seconds:.1f} 秒，大于5分钟，暂不等待。建议在临近时间(如提前2分钟)再运行脚本。")
                    return
                self.log(f"⏳ 正在等待开抢... (剩余 {wait_seconds:.1f} 秒)")
                while (best_candidate['startTime'] - datetime.now()).total_seconds() > 0.5:
                    time.sleep(0.5)
            else:
                 self.log(f"⚡ 当前时间已超过场次时间 {abs(wait_seconds):.1f}s，直接抢兑！")
        self.sign_grab_execute(best_candidate)

    def sign_grab_execute(self, candidate):
        for i in range(1, 6):
            self.log(f"🔥 [第{i}次冲击] 发起兑换请求...")
            try:
                data = {
                    "product_id": candidate['id'],
                    "typeCode": candidate['typeCode']
                }
                url = "https://act.10010.com/SigninApp/convert/prizeConvert"
                headers = {
                    "Origin": "https://img.client.10010.com",
                    "Referer": "https://img.client.10010.com/",
                    "X-Requested-With": "com.sinovatech.unicom.ui"
                }
                res = self.request("post", url, data=data, headers=headers)
                if not res: continue
                result = res.json()
                uuid_val = result.get('data', {}).get('uuid')
                status = result.get('status')
                if status == "0000" and uuid_val:
                    self.log(f"📝 [提交成功] 获取到工单号: {uuid_val}，正在查询最终结果...")
                    check_url = "https://act.10010.com/SigninApp/convert/prizeConvertResult"
                    check_data = { "uuid": uuid_val }
                    check_res = self.request("post", check_url, data=check_data, headers=headers)
                    if not check_res: continue
                    final_res = check_res.json()
                    final_status = final_res.get('status')
                    if final_status == "0000":
                        self.log(f"🎉🎉🎉 [抢兑成功] 恭喜！已成功抢到目标奖品！ 🎉🎉🎉", notify=True)
                        return
                    else:
                        err_code = final_res.get('data', {}).get('errorCode', '')
                        msg = final_res.get('msg', '') or final_res.get('message', '未知原因')
                        detail_msg = final_res.get('data', {}).get('rightBtn', {}).get('name', '')
                        log_msg = f"💔 [抢兑失败] 状态: {final_status}"
                        if err_code: log_msg += f" | 错误码: {err_code}"
                        if detail_msg: log_msg += f" | 详情: {detail_msg}"
                        log_msg += f" | 提示: {msg}"
                        self.log(log_msg, notify=True)
                else:
                    self.log(f"📝 提交结果: {result.get('msg') or result.get('message') or json.dumps(result)}")
                time.sleep(0.2)
            except Exception as e:
                self.log(f"❌ 抢兑异常: {str(e)}")

    def get_wocare_body(self, apiCode, requestData={}):
        timestamp = datetime.now().strftime('%Y%m%d%H%M%S') + str(int(datetime.now().microsecond / 1000)).zfill(3)
        encodedContent = base64.b64encode(json.dumps(requestData, separators=(',', ':')).encode('utf-8')).decode('utf-8')
        body = {
            "version": WOCARE_CONSTANTS["minRetries"],
            "apiCode": apiCode,
            "channelId": WOCARE_CONSTANTS["anotherApiKey"],
            "transactionId": timestamp + self.random_string(6, "0123456789"),
            "timeStamp": timestamp,
            "messageContent": encodedContent
        }
        params_array = []
        for key in sorted(body.keys()):
            params_array.append(f"{key}={body[key]}")
        params_array.append(f"sign={WOCARE_CONSTANTS['anotherEncryptionKey']}")
        sign_str = "&".join(params_array)
        body["sign"] = hashlib.md5(sign_str.encode('utf-8')).hexdigest()
        return body

    def wocare_api(self, apiCode, requestData={}):
        try:
            url = f"https://wocare.unisk.cn/api/v1/{apiCode}"
            body = self.get_wocare_body(apiCode, requestData)
            res = self.request("post", url, data=body)
            if not res: return None
            result = res.json()
            if result.get("messageContent"):
                try:
                    content = result["messageContent"]
                    content = content.replace('\n', '').replace('\r', '').replace(' ', '')
                    content = content.replace('-', '+').replace('_', '/')
                    missing_padding = len(content) % 4
                    if missing_padding:
                        content += '=' * (4 - missing_padding)
                    try:
                        decoded_bytes = base64.b64decode(content)
                        decoded_str = decoded_bytes.decode('utf-8')
                    except UnicodeDecodeError:
                        decoded_str = decoded_bytes.decode('utf-8', errors='replace')
                    except Exception as e:
                        decoded_str = "{}"
                    try:
                        decoded = json.loads(decoded_str, strict=False)
                    except:
                        decoded_str = re.sub(r'[\x00-\x1f\x7f]', '', decoded_str)
                        try:
                            decoded = json.loads(decoded_str, strict=False)
                        except:
                            decoded = {}
                    if isinstance(decoded, dict):
                        if "data" in decoded:
                            result["data"] = decoded["data"]
                        else:
                            result["data"] = decoded
                        if "resultMsg" in decoded:
                            result["resultMsg"] = decoded["resultMsg"]
                        if "resultCode" in decoded:
                            result["resultCode"] = decoded["resultCode"]
                except Exception as e:
                    self.log(f"联通祝福: 解析返回失败: {str(e)}")
            return result
        except Exception as e:
            self.log(f"wocare_api 异常: {str(e)}")
            return None

    def wocare_getToken(self, ticket):
        try:
            url = "https://wocare.unisk.cn/mbh/getToken"
            params = {
                "channelType": WOCARE_CONSTANTS["serviceLife"],
                "type": "02",
                "ticket": ticket,
                "version": COMMON_CONSTANTS["APP_VERSION"],
                "timestamp": datetime.now().strftime('%Y%m%d%H%M%S') + str(int(datetime.now().microsecond / 1000)).zfill(3),
                "desmobile": self.account_mobile,
                "num": "0",
                "postage": self.random_string(32),
                "homePage": "home",
                "duanlianjieabc": "qAz2m",
                "userNumber": self.account_mobile
            }
            res = self.session.get(url, params=params, allow_redirects=False, timeout=15)
            if res.status_code == 302:
                location = res.headers.get("Location", "")
                if location:
                    parsed = urlparse(location)
                    sid = parse_qs(parsed.query).get("sid", [None])[0]
                    if not sid:
                        sid = parse_qs(parsed.query).get("uuid", [None])[0]
                        if sid:
                            self.log(f"联通祝福: 未找到sid，使用uuid替代: {sid}")
                    if sid:
                        self.wocare_sid = sid
                        return self.wocare_loginmbh()
                    else:
                        self.log(f"联通祝福: 没有获取到sid或uuid, Location: {location}")
                else:
                    self.log("联通祝福: 没有获取到location")
            else:
                self.log(f"联通祝福: 获取sid失败[{res.status_code}]")
        except (requests.exceptions.ConnectionError, requests.exceptions.Timeout) as ce:
            self.log("联通祝福: 连接wocare服务失败，可能服务已关闭或网络不可达")
        except Exception as e:
            self.log(f"wocare_getToken 异常: {str(e)}")
        return False

    def wocare_loginmbh(self):
        try:
            apiCode = "loginmbh"
            requestData = {
                "sid": self.wocare_sid,
                "channelType": WOCARE_CONSTANTS["serviceLife"],
                "apiCode": apiCode
            }
            result = self.wocare_api(apiCode, requestData)
            if not result: return False
            responseResult = result
            resultCode = responseResult.get("resultCode", "-1")
            if resultCode == "0000":
                self.wocare_token = responseResult.get("data", {}).get("token")
                self.log("联通祝福: 登录成功")
                return True
            else:
                msg = responseResult.get("resultMsg") or responseResult.get("resultDesc") or ""
                self.log(f"联通祝福: 登录失败[{resultCode}]: {msg}")
        except Exception as e:
            self.log(f"wocare_loginmbh 异常: {str(e)}")
        return False

    def wocare_getDrawTask(self, activity):
        try:
            apiCode = "getDrawTask"
            requestData = {
                "token": self.wocare_token,
                "channelType": WOCARE_CONSTANTS["serviceLife"],
                "type": activity["id"],
                "apiCode": apiCode
            }
            result = self.wocare_api(apiCode, requestData)
            responseResult = result if result else {}
            resultCode = responseResult.get("resultCode", "-1")
            if resultCode == "0000":
                taskList = responseResult.get("data", {}).get("taskList", []) or []
                if not taskList:
                    pass
                else:
                    self.log(f"联通祝福: [{activity['name']}] 查询到 {len(taskList)} 个任务")
                    for task in taskList:
                        ts = task.get("taskStatus")
                        if str(ts) == "0" or not ts:
                            self.wocare_completeTask(activity, task)
            else:
                msg = responseResult.get("resultMsg") or responseResult.get("resultDesc") or ""
                self.log(f"联通祝福: [{activity['name']}]查询任务失败[{resultCode}]: {msg}")
        except Exception as e:
            self.log(f"wocare_getDrawTask 异常: {str(e)}")

    def wocare_completeTask(self, activity, task, taskStep="1"):
        try:
            taskTitle = task.get("title", "")
            action = "领取任务" if taskStep == "1" else "完成任务"
            apiCode = "completeTask"
            requestData = {
                "token": self.wocare_token,
                "channelType": WOCARE_CONSTANTS["serviceLife"],
                "task": task.get("id"),
                "taskStep": taskStep,
                "type": activity["id"],
                "apiCode": apiCode
            }
            result = self.wocare_api(apiCode, requestData)
            responseResult = result if result else {}
            resultCode = responseResult.get("resultCode", "-1")
            if resultCode == "0000":
                self.log(f"联通祝福: {action}[{taskTitle}]成功")
                if taskStep == "1":
                    time.sleep(1)
                    self.wocare_completeTask(activity, task, "4")
            else:
                msg = responseResult.get("resultMsg") or responseResult.get("resultDesc") or ""
                self.log(f"联通祝福: [{activity['name']}]{action}[{taskTitle}]失败[{resultCode}]: {msg}")
        except Exception as e:
            self.log(f"wocare_completeTask 异常: {str(e)}")

    def wocare_getSpecificityBanner(self):
        try:
            apiCode = "getSpecificityBanner"
            requestData = {
                "token": self.wocare_token,
                "apiCode": apiCode
            }
            result = self.wocare_api(apiCode, requestData)
            responseResult = result if result else {}
            resultCode = responseResult.get("resultCode", "-1")
            if resultCode == "0000":
                bannerList = responseResult.get("data", []) or []
                if not bannerList:
                    self.log(f"联通祝福: 获取动态 Banner 列表为空，接口明细: {responseResult}")
                for banner in bannerList:
                    if str(banner.get("activityStatus")) == "0" and str(banner.get("isDeleted")) == "0":
                        self.wocare_getDrawTask(banner)
                        self.wocare_loadInit(banner)
            else:
                msg = responseResult.get("resultMsg") or responseResult.get("resultDesc", "")
                self.log(f"联通祝福: 进入活动失败[{resultCode}]: {msg}")
        except Exception as e:
            self.log(f"wocare_getSpecificityBanner 异常: {str(e)}")

    def wocare_loadInit(self, activity):
        try:
            apiCode = "loadInit"
            requestData = {
                "token": self.wocare_token,
                "channelType": WOCARE_CONSTANTS["serviceLife"],
                "type": activity["id"],
                "apiCode": apiCode
            }
            result = self.wocare_api(apiCode, requestData)
            responseResult = result if result else {}
            resultCode = responseResult.get("resultCode", "-1")
            if resultCode == "0000":
                responseData = responseResult.get("data", {}) or {}
                activeModuleGroupId = responseData.get("zActiveModuleGroupId")
                drawCount = 0
                aid = activity["id"]
                if aid == 2:
                    isPartake = responseData.get("data", {}).get("isPartake") or 0
                    if not isPartake:
                        drawCount = 1
                elif aid == 3:
                    drawCount = int(responseData.get("raffleCountValue", 0) or 0)
                elif aid == 4:
                    drawCount = int(responseData.get("mhRaffleCountValue", 0) or 0)
                if drawCount > 0:
                     self.log(f"联通祝福: [{activity['name']}] 可抽奖次数 {drawCount}")
                else:
                     self.log(f"联通祝福: [{activity['name']}] 今日已无抽奖机会")
                while drawCount > 0:
                    time.sleep(2)
                    self.wocare_luckDraw(activity, activeModuleGroupId)
                    drawCount -= 1
            else:
                msg = responseResult.get("resultMsg") or responseResult.get("resultDesc") or ""
                self.log(f"联通祝福: [{activity['name']}]查询活动失败[{resultCode}]: {msg}")
        except Exception as e:
            self.log(f"wocare_loadInit 异常: {str(e)}")

    def wocare_luckDraw(self, activity, activeModuleGroupId):
        try:
            apiCode = "luckDraw"
            requestData = {
                "token": self.wocare_token,
                "channelType": WOCARE_CONSTANTS["serviceLife"],
                "zActiveModuleGroupId": activeModuleGroupId,
                "type": activity["id"],
                "apiCode": apiCode
            }
            result = self.wocare_api(apiCode, requestData)
            responseResult = result if result else {}
            resultCode = responseResult.get("resultCode", "-1")
            if resultCode == "0000":
                resultData = responseResult.get("data", {}) or {}
                drawResultCode = resultData.get("resultCode", "-1")
                if drawResultCode == "0000":
                    prize = resultData.get("data", {}).get("prize", {})
                    prizeName = prize.get("prizeName", "")
                    prizeDesc = prize.get("prizeDesc", "")
                    self.log(f"联通祝福: [{activity['name']}]抽奖: {prizeName}[{prizeDesc}]", notify=True)
                else:
                    msg = responseResult.get("resultMsg") or responseResult.get("resultDesc") or ""
                    if msg.lower() == "success":
                        self.log(f"联通祝福: [{activity['name']}] 未中奖 (继续努力)")
                    else:
                        self.log(f"联通祝福: [{activity['name']}] 抽奖并未中奖: {msg}")
            else:
                msg = responseResult.get("resultMsg") or responseResult.get("resultDesc") or ""
                if msg.lower() == "success":
                    self.log(f"联通祝福: [{activity['name']}] 未中奖 (继续努力)")
                else:
                    self.log(f"联通祝福: [{activity['name']}] 抽奖异常[{resultCode}]: {msg}")
        except Exception as e:
            self.log(f"wocare_luckDraw 异常: {str(e)}")

    def parse_jwt_payload(self, token):
        try:
            payload = token.split('.')[1]
            padding = len(payload) % 4
            if padding:
                payload += '=' * (4 - padding)
            payload = payload.replace('-', '+').replace('_', '/')
            decoded_bytes = base64.b64decode(payload)
            return json.loads(decoded_bytes.decode('utf-8'))
        except Exception as e:
            self.log(f"JWT Decode Error: {e}")
            return {}

    def generate_market_signature_headers(self, user_token, query_string="", json_body=""):
        try:
            token = user_token.replace('Bearer ', '')
            payload = self.parse_jwt_payload(token)
            login_id = payload.get('loginId', '')
            app_secret = hashlib.md5(f"al:ak:{login_id}".encode('utf-8')).hexdigest()
            nonce = str(uuid.uuid4())
            message = f"{login_id}{app_secret}{nonce}{query_string or ''}{json_body or ''}"
            signature = base64.b64encode(
                hmac.new(
                    app_secret.encode('utf-8'),
                    message.encode('utf-8'),
                    digestmod=hashlib.sha256
                ).digest()
            ).decode('utf-8')
            return {
                'X-User-Id': login_id,
                'X-Nonce': nonce,
                'X-Timestamp': str(int(time.time() * 1000)),
                'X-Signature': signature,
                'Content-Type': 'application/json'
            }
        except Exception as e:
            self.log(f"Signature Generation Error: {e}")
            return {}

    def get_market_headers(self, user_token):
        return {
            'User-Agent': COMMON_CONSTANTS['MARKET_UA'],
            'Authorization': f"Bearer {user_token}",
            'Content-Type': 'application/json',
            'X-Requested-With': 'com.sinovatech.unicom.ui'
        }

    def market_get_ticket(self):
        self.log("权益超市: 正在获取 ticket...")
        target_url = "https://contact.bol.wo.cn/market"
        res = self.openPlatLineNew(target_url)
        if res and 'ticket' in res:
            self.log("权益超市: 获取ticket成功")
            return res['ticket']
        self.log("权益超市: 获取ticket失败")
        return None

    def market_get_user_token(self, ticket):
        url = f"https://backward.bol.wo.cn/prod-api/auth/marketUnicomLogin?ticket={ticket}"
        headers = {
            'User-Agent': COMMON_CONSTANTS['MARKET_UA'],
            'Connection': "Keep-Alive",
            'Accept-Encoding': "gzip",
        }
        for attempt in range(1, 4):
            try:
                self.log(f"权益超市: 正在获取 userToken...{f' (第{attempt}次重试)' if attempt > 1 else ''}")
                res = self.session.post(url, headers=headers, timeout=30).json()
                if res.get('code') == 200:
                    user_token = res.get('data', {}).get('token')
                    if user_token:
                        self.log("权益超市: 获取userToken成功")
                        return user_token
                self.log(f"权益超市: 获取userToken失败: {res.get('msg')}")
            except Exception as e:
                self.log(f"权益超市: 获取userToken异常: {e}")
            if attempt < 3:
                self.log(f"权益超市: 等待5秒后重试...")
                time.sleep(5)
        return None

    def market_get_raffle(self, user_token):
        self.log("权益超市: 正在查询奖品池...")
        try:
            timestamp = int(time.time() * 1000)
            query_string = f"id=12&timeVerRan={timestamp}"
            json_body = "{}"
            sig_headers = self.generate_market_signature_headers(user_token, query_string, json_body)
            url = f"https://backward.bol.wo.cn/prod-api/promotion/home/raffleActivity/prizeList?{query_string}"
            headers = self.get_market_headers(user_token)
            headers.update(sig_headers)
            headers['Referer'] = 'https://contact.bol.wo.cn/market'
            headers['Origin'] = 'https://contact.bol.wo.cn'
            res = self.session.post(url, headers=headers, data=json_body).json()
            if res.get('code') == 200 and isinstance(res.get('data'), list):
                keywords = ['月卡', '月会员', '月度', 'VIP月', '一个月', '周卡']
                exclude = ['5G宽视界', '沃视频']
                live_prizes = []
                for p in res['data']:
                    vip_prob = float(p.get('probabilityVip') or p.get('newVipProbability') or 0)
                    norm_prob = float(p.get('probability') or 0)
                    name = p.get('name', '')
                    daily_limit = int(p.get('dailyPrizeLimit') or 0)
                    match = any(k in name for k in keywords)
                    not_excluded = not any(e in name for e in exclude)
                    has_stock = daily_limit > 0
                    has_chance = norm_prob > 0 or vip_prob > 0
                    if match and not_excluded and has_stock and has_chance:
                        live_prizes.append(p)
                        total_limit = int(p.get('quantity') or 0)
                        self.log(f"权益超市: 【{name}】监测到放水 (日库存:{daily_limit}, 总库存:{total_limit}, 普通概率:{(norm_prob * 100):.4f}%, VIP概率:{(vip_prob * 100):.4f}%)")
                if live_prizes:
                    return True
            self.log("权益超市: 📢 未监测到高价值权益放水")
            return False
        except Exception as e:
            self.log(f"权益超市: 查询奖品池异常: {e}")
            return False

    def market_get_raffle_count(self, user_token):
        try:
            timestamp = int(time.time() * 1000)
            query_string = f"id=12&channel=unicomTab&timeVerRan={timestamp}"
            json_body = "{}"
            sig_headers = self.generate_market_signature_headers(user_token, query_string, json_body)
            url = f"https://backward.bol.wo.cn/prod-api/promotion/home/raffleActivity/getUserRaffleCountExt?{query_string}"
            headers = self.get_market_headers(user_token)
            headers.update(sig_headers)
            headers['Referer'] = 'https://contact.bol.wo.cn/market'
            headers['Origin'] = 'https://contact.bol.wo.cn'
            res = self.session.post(url, headers=headers, data=json_body).json()
            count = 0
            if res.get('code') == 200:
                data = res.get('data')
                if isinstance(data, dict):
                    count = int(data.get('raffleCount') or 0)
                else:
                    count = int(data or 0)
            if count > 0:
                self.log(f"权益超市: ✅ 当前抽奖次数: {count}")
                for i in range(count):
                    self.log(f"权益超市: 🎯 第 {i+1} 次抽奖...")
                    if not self.market_user_raffle(user_token):
                        break
                    time.sleep(3 + random.random() * 2)
            else:
                self.log("权益超市: 当前无抽奖次数")
        except Exception as e:
            self.log(f"权益超市: 查询抽奖次数异常: {e}")

    def market_user_raffle(self, user_token):
        try:
            timestamp = int(time.time() * 1000)
            query_string = f"id=12&channel=unicomTab&timeVerRan={timestamp}"
            json_body = "{}"
            sig_headers = self.generate_market_signature_headers(user_token, query_string, json_body)
            url = f"https://backward.bol.wo.cn/prod-api/promotion/home/raffleActivity/userRaffle?{query_string}"
            headers = self.get_market_headers(user_token)
            headers.update(sig_headers)
            headers['Referer'] = 'https://contact.bol.wo.cn/market'
            res = self.session.post(url, headers=headers, data=json_body).json()
            if res.get('code') == 200:
                data = res.get('data', {})
                prize_name = data.get('prizesName', '')
                message = data.get('message') or res.get('msg') or ""
                if prize_name and "谢谢参与" not in prize_name:
                    self.log(f"权益超市: 🎉 抽奖成功: {prize_name}", notify=True)
                    return True
                self.log(f"权益超市: 💨 未中奖: {message}", notify=True)
                return True
            self.log(f"权益超市: 抽奖失败: {res.get('msg')}")
            return False
        except Exception as e:
            self.log(f"权益超市: 抽奖异常: {e}")
            return False

    def market_get_all_tasks(self, ecs_token, user_token):
        url = "https://backward.bol.wo.cn/prod-api/promotion/activityTask/getAllActivityTasks?activityId=12"
        headers = {
            "Authorization": f"Bearer {user_token}",
            "User-Agent": COMMON_CONSTANTS["MARKET_UA"],
            "Origin": "https://contact.bol.wo.cn",
            "Referer": "https://contact.bol.wo.cn/",
            "Cookie": f"ecs_token={ecs_token}"
        }
        for attempt in range(1, 4):
            try:
                self.log(f"权益超市: 正在获取任务列表...{f' (第{attempt}次重试)' if attempt > 1 else ''}")
                res = self.session.get(url, headers=headers, timeout=15).json()
                if res.get('code') == 200:
                    tasks = res.get('data', {}).get('activityTaskUserDetailVOList', [])
                    self.log(f"权益超市: 成功获取到 {len(tasks)} 个任务")
                    return tasks
                self.log(f"权益超市: 查询任务列表失败: {res.get('msg')}")
            except Exception as e:
                self.log(f"权益超市: 获取任务列表异常: {e}")
            if attempt < 3:
                self.log("权益超市: 等待5秒后重试...")
                time.sleep(5)
        return []

    def market_do_share_list(self, share_list, user_token):
        self.log("权益超市: 开始执行任务...")
        for task in share_list:
            name = task.get('name', '')
            param = task.get('param1', '')
            trigger_time = task.get('triggerTime', 0)
            triggered_time = task.get('triggeredTime', 0)
            if any(k in name for k in ["购买", "秒杀"]):
                 self.log(f"权益超市: 🚫 {name} [跳过]")
                 continue
            if triggered_time >= trigger_time:
                 self.log(f"权益超市: ✅ {name} [已完成]")
                 continue
            url = ""
            if any(k in name for k in ["浏览", "查看"]):
                url = f"https://backward.bol.wo.cn/prod-api/promotion/activityTaskShare/checkView?checkKey={param}"
            elif "分享" in name:
                url = f"https://backward.bol.wo.cn/prod-api/promotion/activityTaskShare/checkShare?checkKey={param}"
            if url:
                try:
                    headers = {
                        "Authorization": f"Bearer {user_token}",
                        "User-Agent": COMMON_CONSTANTS["MARKET_UA"],
                        "Origin": "https://contact.bol.wo.cn",
                        "Referer": "https://contact.bol.wo.cn/"
                    }
                    res = self.session.post(url, json={}, headers=headers, timeout=15).json()
                    if res.get('code') == 200:
                        self.log(f"权益超市: ✅ {name} [执行成功]")
                    else:
                        self.log(f"权益超市: ❌ {name} [执行失败]: {res.get('msg')}")
                except Exception as e:
                    self.log(f"权益超市: ❌ {name} [执行异常]: {e}")
            time.sleep(2)

    def market_task(self, is_query_only=False):
        self.log("==== 权益超市 ====")
        ticket = self.market_get_ticket()
        if not ticket:
            return
        user_token = self.market_get_user_token(ticket)
        if not user_token:
            return
        if is_query_only:
            self.market_watering_task(user_token, query_only=True)
            self.market_points_task(user_token, query_only=True)
            self.query_market_raffle_records(user_token)
            self.query_phone_recharge_records(user_token)
            return
        mc = globalConfig.get("market_config", {})
        if mc.get("run_task", True):
            self.market_watering_task(user_token)
            self.market_points_task(user_token)
            if hasattr(self, 'ecs_token'):
                share_list = self.market_get_all_tasks(self.ecs_token, user_token)
                if share_list:
                    self.market_do_share_list(share_list, user_token)
            else:
                 self.log("权益超市: 缺 ecs_token, 跳过通用任务列表")
        else:
            self.log("权益超市-做任务: ⏭️ 已被总开关关闭，跳过")
        if mc.get("run_draw", True):
            if self.market_get_raffle(user_token):
                self.market_get_raffle_count(user_token)
        else:
            self.log("权益超市-抽奖: ⏭️ 已被总开关关闭，跳过")
        if mc.get("run_claim", False):
            self.log("权益超市-领奖: 自动领奖已开启")
            self.query_phone_recharge_records(user_token)
        else:
            self.log("权益超市-领奖: ⏭️ 未开启自动领奖")
        self.query_market_raffle_records(user_token)
        self.query_phone_recharge_records(user_token)

    def market_watering_task(self, user_token, query_only=False):
        base = 'https://backward.bol.wo.cn/prod-api/'
        headers = self.get_market_headers(user_token)
        headers.update(Origin='https://contact.bol.wo.cn', Referer='https://contact.bol.wo.cn/')
        try:
            status = self.session.get(base+'promotion/activityTask/getMultiCycleProcess',
                                      params={'activityId': 13}, headers=headers, timeout=10).json()
            if status.get('code') != 200:
                self.log('权益超市浇花: ' + response_summary(status))
                return
            data = status.get('data') or {}
            done, total = safe_int(data.get('triggeredTime'), 0), safe_int(data.get('triggerTime'), 0)
            self.log(f'权益超市浇花: {done}/{total}')
            if query_only or total <= 0 or done >= total or str(data.get('createDate', '')).split(' ')[0] == datetime.now().strftime('%Y-%m-%d'):
                return
            login_id = str(self.parse_jwt_payload(user_token).get('loginId', ''))
            if not login_id:
                return
            for attempt in range(5):
                stamp = str(int(time.time()*1000))
                check_key = 'Y1mN8fNYktY0'
                message = f'td:433:tp{check_key}td:334:et{login_id}td:334:et{stamp}td:334:et'
                headers['X-Signature'] = base64.b64encode(hmac.new(login_id.encode(), message.encode(), hashlib.sha256).digest()).decode()
                result = self.session.post(base+'promotion/activityTaskShare/checkWatering',
                                           params={'xbsosjl': check_key, 'timeVerRan': stamp, 'diceid': login_id},
                                           data='{}', headers=headers, timeout=10).json()
                if result.get('code') == 200:
                    self.log('权益超市: 浇花成功')
                    return
                self.log('权益超市浇花: ' + response_summary(result))
                if attempt < 4:
                    time.sleep(3)
        except Exception as e:
            self.log(f'权益超市浇花异常: {type(e).__name__}')

    def market_points_task(self, user_token, query_only=False):
        base = 'https://backward.bol.wo.cn/prod-api/'
        jf = 'https://m.jf.10010.com/jf-external-application/'
        headers = self.get_market_headers(user_token)
        try:
            response = self.session.get(base+'auth/getTicket', params={'channel': 'pointsPlatform'}, headers=headers, timeout=10).json()
            ticket = response.get('data') if response.get('code') == 200 else None
            if not ticket:
                self.log('权益超市积分: 获取ticket失败 ' + response_summary(response))
                return
            jf_headers = {'User-Agent': COMMON_CONSTANTS['MARKET_UA'], 'Accept': 'application/json, text/plain, */*',
                          'pageid': 's782351687947921408', 'content-type': 'application/json;charset=UTF-8',
                          'partnersid': '1703', 'ticket': ticket, 'clienttype': 'marketUnicom', 'origin': 'https://m.jf.10010.com'}
            response = self.session.post(jf+'jftask/taskDetail', json={}, headers=jf_headers, timeout=10).json()
            if response.get('code') != '0000':
                self.log('权益超市积分: ' + response_summary(response))
                return
            tasks = ((response.get('data') or {}).get('taskDetail') or {}).get('taskList') or []
            self.log(f'权益超市积分: 获取到 {len(tasks)} 个任务')
            if not tasks:
                return
            if query_only:
                for task in tasks:
                    self.log(f"权益超市积分: {task.get('taskName')} finish={task.get('finish')}")
                return
            key_response = self.session.get(jf+'jftask/getSecretKey', headers=jf_headers, timeout=10).json()
            secret = (key_response.get('data') or {}).get('secretKey') if key_response.get('code') == '0000' else None
            if not secret:
                self.log('权益超市积分: 缺少签名密钥')
                return
            seen = set()
            for task in tasks:
                name = task.get('taskName', '')
                match = re.search(r'taskFixId=(\d+)', task.get('jumpUrl', ''))
                if task.get('finish') == 1 or '权益超市' in name or any(k in name for k in ('购买', '秒杀')):
                    continue
                if not match or not task.get('taskCode') or match[1] in seen:
                    continue
                seen.add(match[1])
                detail = self.session.get(base+'promotion/activityTask/getActivityTaskDetailByFixId',
                                          params={'taskFixId': match[1]}, headers=headers, timeout=10).json()
                check_key = (detail.get('data') or {}).get('param1') if detail.get('code') == 200 else None
                if not check_key:
                    continue
                time.sleep(2)
                action = 'checkView' if any(k in name for k in ('浏览', '查看')) and '分享' not in name else 'checkShare'
                finished = self.session.post(base+'promotion/activityTaskShare/'+action,
                                            params={'checkKey': check_key}, json={}, headers=headers, timeout=10).json()
                if finished.get('code') != 200 or finished.get('data') is not True:
                    self.log(f'权益超市积分: {name} 操作失败，跳过领奖')
                    continue
                time.sleep(2)
                stamp = str(int(time.time()*1000))
                nonce = ''.join(random.choices('0123456789abcdefghijklmnopqrstuvwxyz', k=8))
                signed = dict(jf_headers)
                signed.update({'x-request-timestamp': stamp, 'x-request-nonce': nonce,
                               'x-request-signature': hmac.new(secret.encode(), (nonce+stamp).encode(), hashlib.sha256).hexdigest()})
                received = self.session.post(jf+'jfmarkettask/receive', json={'taskCode': task['taskCode']},
                                            headers=signed, timeout=10).json()
                if received.get('code') == '0000':
                    self.log(f"权益超市积分: {name} +{(received.get('data') or {}).get('score', 0)}", notify=True)
                else:
                    self.log(f'权益超市积分: {name} {response_summary(received)}')
                time.sleep(3)
        except Exception as e:
            self.log(f'权益超市积分异常: {type(e).__name__}')

    def jfmall_headers(self):
        return {'User-Agent': COMMON_CONSTANTS['MARKET_H5_UA'],
                'Content-Type': 'application/x-www-form-urlencoded',
                'Accept': 'application/json, text/plain, */*',
                'Origin': 'https://img.client.10010.com', 'Referer': 'https://img.client.10010.com/'}

    @staticmethod
    def jfmall_data(response):
        if not isinstance(response, dict) or str(response.get('code')) not in ('0', '0000'):
            return None
        return response.get('data') if response.get('data') is not None else response.get('resdata')

    def jfmall_call(self, action, version, activity, extra=None):
        payload = dict(activity)
        payload.update(extra or {})
        response = self.request('post', f'https://activity.10010.com/welfare-mall-front/ninePalaceGrid/{action}/{version}',
                                data={'params': json.dumps(payload, ensure_ascii=False, separators=(',', ':'))},
                                headers=self.jfmall_headers(), timeout=20,
                                allow_replay=action not in ('luckyDraw', 'doTaskInfo'))
        if response is None:
            return {}
        try:
            return response.json()
        except ValueError:
            self.log(f'积分商城: {action} 非JSON响应 HTTP {response.status_code}')
            return {}

    def jfmall_points(self):
        response = self.request('post', 'https://activity.10010.com/welfare-mall-front/mobile/show/bj2205/v2/1',
                                data={'position': '123', 'isTermShow': '1'}, headers=self.jfmall_headers(), timeout=20)
        if response is None:
            return None
        data = self.jfmall_data(response.json())
        if isinstance(data, dict):
            for item in data.get('data') or []:
                if item.get('name') == '总可用积分':
                    return safe_int(item.get('number'), -1)
        return None

    def jfmall_claim(self, activity, query_only=False):
        response = self.jfmall_call('queryTaskInfo', 'v2', activity)
        data = self.jfmall_data(response)
        if not isinstance(data, dict):
            self.log('积分商城领取: 查询失败 ' + response_summary(response))
            return
        if str(data.get('acState')) != '2':
            self.log(f"积分商城领取: 活动状态 {data.get('acState')}，跳过")
            return
        acted = False
        for task in data.get('tasks') or []:
            name = task.get('taskName') or '积分领取'
            state = str(task.get('isClaimed'))
            stock = str(task.get('isStock')).lower() in ('true', '1')
            if state == '3' or not stock or not task.get('taskId'):
                self.log(f'积分商城: {name} 已领取或无库存')
                continue
            if query_only:
                self.log(f'积分商城: {name} 可领取')
                continue
            result = self.jfmall_call('doTaskInfo', 'v1', activity, {'taskId': task['taskId']})
            if str(result.get('code')) in ('0', '0000'):
                acted = True
                self.log(f'积分商城: {name} 领取成功', notify=True)
            else:
                self.log(f'积分商城: {name} 领取失败 ' + response_summary(result))
                if not result or str(result.get('code')) in ('1120', '1129'):
                    break
        if acted:
            time.sleep(1)
            fresh = self.jfmall_data(self.jfmall_call('queryTaskInfo', 'v2', activity)) or {}
            for task in fresh.get('tasks') or []:
                self.log(f"积分商城回查: {task.get('taskName')} isClaimed={task.get('isClaimed')}")

    def jfmall_draw(self, activity, paid=False, query_only=False):
        label = '积分抽奖' if paid else '九宫格'
        response = self.jfmall_call('findActivity', 'v1', activity)
        info = self.jfmall_data(response)
        if not isinstance(info, dict):
            self.log(f'积分商城{label}: 活动查询失败 ' + response_summary(response))
            return
        if str(info.get('acState')) != '2' or str(info.get('isTarget')).lower() != 'true':
            self.log(f"积分商城{label}: 状态 {info.get('acState')}，目标资格 {info.get('isTarget')}，跳过")
            return
        consumes = str(info.get('luckType')) == '1'
        if consumes != paid:
            self.log(f'积分商城{label}: 活动消耗类型已变化，跳过')
            return
        count_data = self.jfmall_data(self.jfmall_call('findLotteryCount', 'v1', activity))
        if not isinstance(count_data, dict):
            self.log(f'积分商城{label}: 次数查询失败')
            return
        count = max(0, safe_int(count_data.get('drawCount')))
        limit = max(0, safe_int(os.getenv('jfPointMax', '3'), 3)) if paid else 3
        todo = min(count, limit)
        cost = safe_int(info.get('consumptionIntegral'), 10) if paid else 0
        if paid:
            points = self.jfmall_points()
            if points is None or points < 0 or cost <= 0:
                self.log('积分商城: 积分余额或消耗查询失败，跳过积分抽奖')
                return
            reserve = max(0, safe_int(os.getenv('jfPointKeep', '0')))
            todo = min(todo, max(0, (points - reserve) // cost))
            self.log(f'积分商城: 可用积分 {points}，单次消耗 {cost}，本轮最多 {todo} 次')
        else:
            self.log(f'积分商城九宫格: 剩余 {count} 次，本轮最多 {todo} 次')
        if query_only:
            return
        imei = self.session.cookies.get_dict().get('devicedId') or self.session.cookies.get_dict().get('d_deviceCode') or self.unicomTokenId
        for index in range(todo):
            seq = uuid.uuid4().hex
            params = {'reqSeq': seq, 'imei': imei}
            result = self.jfmall_call('luckyDraw', 'v1', activity, params)
            code = str(result.get('code', ''))
            if code in ('0', '0000'):
                prize = ''
                poll_ok = True
                for poll in range(4):
                    polled = self.jfmall_call('findWinInfo', 'v1', activity, params)
                    if str(polled.get('code')) == '1123':
                        break
                    winner = self.jfmall_data(polled)
                    if not isinstance(winner, dict):
                        poll_ok = False
                        self.log(f"积分商城{label}: 结果查询未确认 [{polled.get('code', '')}] "
                                 + response_summary(polled) + f'，reqSeq={seq}')
                        break
                    if str(winner.get('isWin')).lower() in ('true', '1'):
                        prize = winner.get('prizeName') or '未知奖品'
                        break
                    if str(winner.get('isWin')).lower() not in ('false', '0'):
                        poll_ok = False
                        self.log(f'积分商城{label}: 结果缺少中奖状态，reqSeq={seq}')
                        break
                    if poll < 3:
                        time.sleep(1)
                self.log(f'积分商城{label}: 第{index + 1}次 ' + (prize or ('未中奖' if poll_ok else '结果待确认')), notify=bool(prize))
                if not poll_ok:
                    break
            elif code == '1123':
                self.log(f'积分商城{label}: 未中奖')
            else:
                self.log(f'积分商城{label}: 停止 [{code}] ' + response_summary(result) + f'，reqSeq={seq}')
                break
            if index + 1 < todo:
                fresh = self.jfmall_data(self.jfmall_call('findLotteryCount', 'v1', activity))
                if not isinstance(fresh, dict) or safe_int(fresh.get('drawCount')) <= 0:
                    break
                time.sleep(random.uniform(10, 15) if paid else random.uniform(5, 9))

    def jfmall_task(self, is_query_only=False):
        self.log('==== 联通积分商城 ====')
        config = globalConfig.get('jfmall_config', {})
        activities = [
            ('run_claim', 'jfClaimAcId', 'AC20261026163502', 'jfClaimFrom', 'ZXGS97000020397'),
            ('run_draw', 'nineGridAcId', 'AC20260920094443', 'nineGridFrom', 'ZXGS97000020362'),
            ('run_points', 'jfPointAcId', 'AC20261111142835', 'jfPointFrom', 'ZXGS97000020414'),
        ]
        for switch, id_env, activity_id, from_env, source in activities:
            if not config.get(switch, True):
                continue
            activity = {'acId': os.getenv(id_env, activity_id), 'from': os.getenv(from_env, source)}
            try:
                if switch == 'run_claim':
                    self.jfmall_claim(activity, query_only=is_query_only)
                else:
                    self.jfmall_draw(activity, paid=switch == 'run_points', query_only=is_query_only)
            except Exception as e:
                self.log(f'积分商城异常: {type(e).__name__}')

    def init_cloud_urls(self):
        if not hasattr(self, 'cloudDiskUrls'):
            self.cloudDiskUrls = {
                'getTicketByNative': "https://m.client.10010.com/edop_ng/getTicketByNative",
                'ltypDispatcher': "https://panservice.mail.wo.cn/wohome/dispatcher",
                'wohomeDispatcher': "https://s.pan.wo.cn/wohome/dispatcher",
                'getScanState': "https://s.pan.wo.cn/wohome/intelligentClean/getScanStateAndResult",
                'getCleanData': "https://s.pan.wo.cn/wohome/intelligentClean/getCleanData",
                'batchClean': "https://s.pan.wo.cn/wohome/intelligentClean/batchClean",
            }

    def getTicketByNative_cloud(self):
        for attempt in range(1, 4):
            try:
                url = f"{self.cloudDiskUrls['getTicketByNative']}?appId=edop_unicom_d67b3e30&token={self.ecs_token}"
                headers = {
                    'User-Agent': "Mozilla/5.0 (iPhone; CPU iPhone OS 16_6 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/15E148 unicom{version:iphone_c@12.0301}",
                    'Connection': "Keep-Alive",
                    'Accept-Encoding': "gzip",
                }
                res = self.session.get(url, headers=headers).json()
                if res.get('ticket'):
                    self.cloudDisk.ticket = res['ticket']
                    return res['ticket']
                elif str(res.get('code')) == "9999":
                    self.log(f"getTicketByNative_cloud 票据失效或被拦截: {res}")
            except Exception as e:
                err_msg = str(e)
                if attempt < 3 and os.environ.get("UNICOM_PROXY_API") and ("Max retries exceeded" in err_msg or "timed out" in err_msg.lower() or "connection" in err_msg.lower() or "SOCKS" in err_msg):
                    self.log(f"getTicketByNative_cloud 第{attempt}次异常触发故障转移: {err_msg}")
                    self.failover_proxy()
                    continue
                self.log(f"getTicketByNative_cloud 第{attempt}次重试 - 异常: {e}")
                time.sleep(2)
        return None

    def get_ltypDispatcher_cloud(self, ticket):
        for attempt in range(1, 4):
            try:
                timestamp = str(int(time.time() * 1000))
                result_rnd = str(random.randint(123456, 199999))
                string_to_hash = "HandheldHallAutoLoginV2" + timestamp + result_rnd + "wohome"
                sign = hashlib.md5(string_to_hash.encode()).hexdigest()
                payload = {
                    "header": {
                        "key": "HandheldHallAutoLoginV2",
                        "resTime": timestamp,
                        "reqSeq": result_rnd,
                        "channel": "wohome",
                        "version": "",
                        "sign": sign
                    },
                    "body": {
                        "clientId": "1001000003",
                        "ticket": ticket
                    }
                }
                url = self.cloudDiskUrls['ltypDispatcher']
                headers = {'User-Agent': "Dalvik/2.1.0 (Linux; U; Android 12; leijun Pro Build/SKQ1.22013.001);unicom{version:android@11.0702}"}
                res = self.session.post(url, json=payload, headers=headers).json()
                token = res.get('RSP', {}).get('DATA', {}).get('token')
                if token:
                    self.cloudDisk.userToken = token
                    return token
            except Exception as e:
                 err_msg = str(e)
                 if attempt < 3 and os.environ.get("UNICOM_PROXY_API") and ("Max retries exceeded" in err_msg or "timed out" in err_msg.lower() or "connection" in err_msg.lower() or "SOCKS" in err_msg):
                     self.log(f"get_ltypDispatcher_cloud 第{attempt}次异常触发故障转移: {err_msg}")
                     self.failover_proxy()
                     continue
                 self.log(f"get_ltypDispatcher_cloud 第{attempt}次重试 - 异常: {e}")
                 time.sleep(2)
        return None

    def get_cloud_upload_name_cloud(self):
        return os.environ.get("UNICOM_CLOUD_UPLOAD_FILENAME", "8648").strip() or "8648"

    def encrypt_data_cloud(self, text, token):
        key_padded = str(token).ljust(16)[:16]
        cipher = AES.new(key_padded.encode(), AES.MODE_CBC, b"wNSOYIB1k1DjY5lA")
        return base64.b64encode(cipher.encrypt(pad(str(text).encode(), AES.block_size, style="pkcs7"))).decode()

    def query_all_files_cloud(self, space_type="0", parent_directory_id="0", page_num=0, page_size=500):
        token = getattr(self.cloudDisk, 'userToken', '')
        if not token:
            return {}
        res = self.request_wohome_dispatcher_cloud("QueryAllFiles", {
            "clientId": "1001000035",
            "spaceType": str(space_type),
            "sortRule": "0",
            "parentDirectoryId": str(parent_directory_id),
            "pageNum": str(page_num),
            "pageSize": int(page_size),
        }, timeout=15)
        rsp = res.get('RSP', {})
        if str(rsp.get('RSP_CODE')) != '0000' or not rsp.get('DATA'):
            return {}
        try:
            key_padded = token.ljust(16)[:16]
            cipher = AES.new(key_padded.encode(), AES.MODE_CBC, b"wNSOYIB1k1DjY5lA")
            plain = unpad(cipher.decrypt(base64.b64decode(rsp['DATA'])), AES.block_size, style="pkcs7").decode('utf-8', errors='ignore')
            return json.loads(plain)
        except Exception as e:
            self.log(f"云盘任务: 查询根目录文件失败: {e}")
            return {}

    def request_wohome_dispatcher_cloud(self, key, param, timeout=15, client_id="1001000035"):
        token = getattr(self.cloudDisk, 'userToken', '')
        if not token:
            return {}
        timestamp = str(int(time.time() * 1000))
        req_seq = str(random.randint(10000, 99999))
        payload = {
            "header": {
                "key": key,
                "resTime": timestamp,
                "reqSeq": req_seq,
                "channel": "wohome",
                "version": "",
                "sign": hashlib.md5(f"{key}{timestamp}{req_seq}wohome".encode()).hexdigest().upper(),
            },
            "body": {
                "param": self.encrypt_data_cloud(json.dumps(param, ensure_ascii=False, separators=(',', ':')), token),
            },
        }
        headers = {
            'X-YP-Device-Id': 'kQ+77Ax9QjhBHAFAAVbCoTTly6IDtegY',
            'accesstoken': token,
            'appversion': '5.5.0',
            'bundleid': 'com.chinaunicom.bol.cloudapp',
            'platfomr': '1',
            'width': '900',
            'height': '1600',
            'appchannel': 'yyb',
            'app-type': 'liantongyunpanapp',
            'User-Agent': 'LianTongYunPan/5.5.0 (Android 9)',
            'network-type': 'mobile',
            'oaid': '00000000',
            'Access-Token': token,
            'App-Version': 'yp-app/5.5.0',
            'platform': '1',
            'sys-version': 'Android/9',
            'Sys-Version': 'Android/9',
            'Client-Id': str(client_id),
            'Content-Type': 'application/json; charset=utf-8',
        }
        try:
            return self.session.post(self.cloudDiskUrls.get('wohomeDispatcher') or self.cloudDiskUrls['ltypDispatcher'], json=payload, headers=headers, timeout=timeout).json()
        except Exception as e:
            self.log(f"云盘任务: [{key}] 请求失败: {e}")
            return {}

    def list_upload_named_files_cloud(self, max_pages=4):
        upload_name = self.get_cloud_upload_name_cloud().strip()
        if not upload_name:
            return []
        pattern = re.compile(rf"^{re.escape(upload_name)}(?:\(\d+\))?(?:\.[^.]+)?$")
        matched = []
        seen = set()
        page_num = 0
        while page_num < max_pages:
            data = self.query_all_files_cloud("0", "0", page_num, 500)
            page_files = data.get('files') or []
            if not page_files:
                break
            for item in page_files:
                file_id = item.get('id')
                file_name = str(item.get('name', '')).strip()
                if file_id and file_id not in seen and pattern.match(file_name):
                    seen.add(file_id)
                    matched.append(item)
            if len(page_files) < 500:
                break
            page_num += 1
        return matched

    def delete_root_files_cloud(self, items, space_type="0"):
        targets = []
        for item in items or []:
            item_id = str(item.get('id', '')).strip()
            if not item_id:
                continue
            targets.append((item_id, str(item.get('type', '1')) == '0'))
        deleted = 0
        for offset in range(0, len(targets), 100):
            batch = targets[offset:offset + 100]
            dir_list = [item_id for item_id, is_dir in batch if is_dir]
            file_list = [item_id for item_id, is_dir in batch if not is_dir]
            if not dir_list and not file_list:
                continue
            res = self.request_wohome_dispatcher_cloud("DeleteFile", {
                "spaceType": str(space_type),
                "vipLevel": "0",
                "dirList": dir_list,
                "fileList": file_list,
                "clientId": "1001000035",
            }, timeout=20)
            rsp = res.get('RSP', {})
            batch_idx = offset // 100 + 1
            if str(rsp.get('RSP_CODE')) == '0000':
                deleted += len(batch)
                self.log(f"云盘任务: 第{batch_idx}批根目录删除成功，共{len(batch)}个文件")
            else:
                self.log(f"云盘任务: 第{batch_idx}批根目录删除失败: {rsp.get('RSP_DESC') or res}")
            time.sleep(1)
        return deleted

    def clean_duplicate_files_cloud(self):
        token = getattr(self.cloudDisk, 'userToken', '')
        if not token:
            return
        self.log("云盘任务: 开始清理云盘重复文件")
        cloud_headers = {
            'User-Agent': "Mozilla/5.0 (iPhone; CPU iPhone OS 16_6 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) LianTongYunPan/5.1.0 (iPhone; iOS 16.6)",
            'Accept': 'application/json, text/plain, */*',
            'Content-Type': 'application/json',
            'Accept-Encoding': 'br;q=1.0, gzip;q=0.9, deflate;q=0.8',
            'Access-Token': token, 'X-YP-Access-Token': token,
            'Client-Id': '1001000035', 'X-YP-Client-Id': '1001000035',
            'App-Version': 'yp-app/5.1.0', 'app-type': 'liantongyunpanapp',
            'Sys-Version': 'iOS/16.6',
        }
        uploaded_count = int(getattr(self.cloudDisk, 'uploadedFileCount', 0) or 0)
        retry_count = 6 if uploaded_count > 0 else 1
        task_id = ""
        file_ids = []
        for attempt in range(1, retry_count + 1):
            try:
                res = self.session.post(
                    self.cloudDiskUrls['getScanState'], json={
                        "pathLevelList": [{"levelType": "space", "levelName": "个人云", "busId": "0"}]
                    }, headers=cloud_headers, timeout=10,
                ).json()
            except Exception as e:
                self.log(f"云盘任务: 获取扫描状态失败: {e}")
                return
            if res.get('meta', {}).get('code') != '200':
                self.log("云盘任务: 获取扫描状态失败")
                return
            task_id = ""
            for item in res.get('result', {}).get('subTaskList', []):
                if item.get('taskId'):
                    task_id = item['taskId']
                    break
            if task_id:
                file_ids = []
                page = max_page = 1
                while page <= max_page:
                    try:
                        page_res = self.session.post(
                            self.cloudDiskUrls['getCleanData'], json={
                                "pageNum": page, "taskId": task_id, "type": 3, "pageSize": 50,
                            }, headers=cloud_headers, timeout=10,
                        ).json()
                    except Exception as e:
                        self.log(f"云盘任务: 获取第{page}页清理数据失败: {e}")
                        return
                    if page_res.get('meta', {}).get('code') != '200':
                        break
                    max_page = page_res.get('result', {}).get('maxPageNum', 1)
                    for group in page_res.get('result', {}).get('fileGroupList', []):
                        for fi, file_item in enumerate(group.get('fileList', [])):
                            if fi <= 0 or not file_item.get('fileId'):
                                continue
                            file_ids.append({"fileId": file_item['fileId'], "spaceType": file_item.get('spaceType', '0')})
                    page += 1
            if file_ids:
                self.log(f"云盘任务: 第{attempt}次重复扫描完成，共{len(file_ids)}个重复文件")
                break
            if attempt < retry_count:
                wait_seconds = min(5 + (attempt - 1) * 2, 12)
                self.log(f"云盘任务: 第{attempt}次重复扫描未发现可清理文件，{wait_seconds}秒后重试")
                time.sleep(wait_seconds)
        if not file_ids:
            named_files = self.list_upload_named_files_cloud() if uploaded_count > 0 else []
            if named_files:
                preview = "、".join(item.get('name', '') for item in named_files[:6]).strip("、")
                more = "..." if len(named_files) > 6 else ""
                self.log(f"云盘任务: 智能清理未识别到重复项，但根目录检测到{len(named_files)}个[{self.get_cloud_upload_name_cloud()}]系列文件: {preview}{more}")
                deleted = self.delete_root_files_cloud(named_files)
                self.cloudDisk.uploadedFileCount = 0
                if deleted:
                    self.log(f"云盘任务: 已通过官方删除接口清理{deleted}个[{self.get_cloud_upload_name_cloud()}]系列文件")
                else:
                    self.log(f"云盘任务: [{self.get_cloud_upload_name_cloud()}]系列文件删除失败")
            else:
                self.cloudDisk.uploadedFileCount = 0
                self.log("云盘任务: 无重复文件")
            return
        for offset in range(0, len(file_ids), 100):
            batch = file_ids[offset:offset + 100]
            batch_idx = offset // 100 + 1
            try:
                batch_res = self.session.post(
                    self.cloudDiskUrls['batchClean'], json={
                        "fileList": batch, "taskType": 3, "taskId": task_id,
                    }, headers=cloud_headers, timeout=30,
                ).json()
                code = batch_res.get('meta', {}).get('code')
                self.log(f"云盘任务: 第{batch_idx}批清理: {'成功' if code == '200' else '失败'}")
            except Exception as e:
                self.log(f"云盘任务: 第{batch_idx}批清理失败: {e}")
            time.sleep(2)
        named_files = self.list_upload_named_files_cloud() if uploaded_count > 0 else []
        if named_files:
            preview = "、".join(item.get('name', '') for item in named_files[:6]).strip("、")
            more = "..." if len(named_files) > 6 else ""
            self.log(f"云盘任务: 智能清理后根目录仍检测到{len(named_files)}个[{self.get_cloud_upload_name_cloud()}]系列文件: {preview}{more}")
            deleted = self.delete_root_files_cloud(named_files)
            if deleted:
                self.log(f"云盘任务: 已通过官方删除接口补充清理{deleted}个[{self.get_cloud_upload_name_cloud()}]系列文件")
        self.cloudDisk.uploadedFileCount = 0
        self.log("云盘任务: 云盘重复文件清理完成")

    def ltyp_task(self, is_query_only=False):
        self.log("==== 联通云盘任务 ====")
        self.growth_task(is_query_only=is_query_only)
        self.movie_task(is_query_only=is_query_only)
        self.init_cloud_urls()
        class CloudDiskState: pass
        self.cloudDisk = CloudDiskState()
        if not self.ecs_token:
            self.log("云盘任务: 缺少 ecs_token，跳过。")
            return
        ticket = self.getTicketByNative_cloud()
        if not ticket:
            return
        token = self.get_ltypDispatcher_cloud(ticket)
        if not token:
            return
        if is_query_only:
            self.log("云盘任务: [查询模式] 登录成功，跳过活动和文件清理")
            return
        if HOMETOWN_ENABLE:
            self.hometown_task(token)
        self.island_task(token)
        self.clean_duplicate_files_cloud()

    def growth_headers(self):
        token = getattr(self, 'growth_token', '')
        stamp = str(int(time.time() * 1000))
        headers = {
            'User-Agent': COMMON_CONSTANTS['MARKET_H5_UA'],
            'Accept': 'application/json, text/plain, */*', 'Content-Type': 'application/json',
            'clientId': '1001000035', 'X-YP-Client-Id': '1001000035',
            'Access-Token': token, 'X-YP-Access-Token': token, 'token': token,
            'X-SH-Access-Token': '', 'source-type': 'woapi', 'X-YP-GRAY-FLAG': 'undefined',
            'requestTime': stamp, 'X-Timestamp': stamp,
            'Origin': 'https://panservice.mail.wo.cn',
            'Referer': 'https://panservice.mail.wo.cn/h5/activitymobile/aligrowth/receive?activityId=NDI%3D&touchpoint=300300010032',
        }
        if getattr(self, 'growth_session_id', ''):
            headers['X-Session-Id'] = self.growth_session_id
        return headers

    def growth_request(self, path, payload=None, method='post', sign_key=None):
        body = dict(payload or {})
        if sign_key:
            stamp = self.growth_request('/activity/getTimestamp', {'key': sign_key})
            stamp = stamp.get('result') or {}
            if not stamp.get('nonce') or stamp.get('timestamp') is None:
                self.log('个人成长季: 获取签名时间戳失败')
                return {}
            body.update(nonce=stamp['nonce'], timestamp=stamp['timestamp'])
            body['sign'] = self.hometown_sign_payload(body, self.growth_session_key)
        response = self.session.request(method, 'https://panservice.mail.wo.cn' + path,
                                        headers=self.growth_headers(), timeout=30,
                                        allow_replay=path != '/activity/lottery',
                                        **({'params': body} if method == 'get' else {'json': body}))
        return response.json() if response is not None else {}

    def growth_login(self):
        entry = self.openPlatLineNew('https://contact.bol.wo.cn/market')
        if not entry or not entry.get('ticket'):
            return False
        stamp, seq = int(time.time() * 1000), random.randint(100000, 189999)
        payload = {
            'header': {'key': 'HandheldHallAutoLogin', 'resTime': stamp, 'reqSeq': seq,
                       'channel': '100002', 'version': '',
                       'sign': hashlib.md5(f'HandheldHallAutoLogin{stamp}{seq}100002'.encode()).hexdigest()},
            'body': {'clientId': '1001000035', 'ticket': entry['ticket']},
        }
        result = self.session.post('https://panservice.mail.wo.cn/wohome/dispatcher', json=payload,
                                   headers={'User-Agent': COMMON_CONSTANTS['MARKET_H5_UA'],
                                            'client-id': '1001001000', 'x-yp-client-id': '1001001000',
                                            'Origin': 'https://panservice.mail.wo.cn'}, timeout=30).json()
        self.growth_token = ((result.get('RSP') or {}).get('DATA') or {}).get('token', '')
        if not self.growth_token:
            self.log('个人成长季: 云盘登录失败 ' + response_summary(result))
            return False
        self.growth_session_id = ''
        public = self.growth_request('/api-user/v2/key/public', method='get')
        if not public.get('result'):
            self.log('个人成长季: 公钥获取失败 ' + response_summary(public))
            return False
        rsa_key = RSA.import_key(base64.b64decode(public['result']))
        aes_key = os.urandom(32)
        encrypted = PKCS1_OAEP.new(rsa_key, hashAlgo=SHA256).encrypt(aes_key)
        exchange = self.growth_request('/api-user/v2/key/exchange',
                                       {'encryptedKey': base64.b64encode(encrypted).decode()})
        if str((exchange.get('meta') or {}).get('code')) != '200':
            self.log('个人成长季: 会话交换失败 ' + response_summary(exchange))
            return False
        result = exchange.get('result') or {}
        blob = base64.b64decode(result.get('key') or '')
        if len(blob) < 28 or not result.get('sessionId'):
            self.log('个人成长季: 会话密钥响应不完整')
            return False
        raw = AES.new(aes_key, AES.MODE_GCM, nonce=blob[:12]).decrypt_and_verify(blob[12:-16], blob[-16:])
        self.growth_session_id = result['sessionId']
        self.growth_session_key = base64.b64encode(raw).decode()
        return True

    def growth_ai_task(self, name, model_id, tag, count, done_before=0):
        payload = {'input': '帮我整理学习笔记', 'platform': 2, 'modelId': model_id, 'tag': tag,
                   'conversationId': '', 'knowledgeId': '', 'referFileInfo': [], 'questionType': ''}
        if model_id == 2:
            payload['input'] = '帮我总结一下知识库里的内容'
            page = 'knowledgeChat?activityId=NDI%3D&touchpoint=300300010032&fromActivity=true'
        elif tag:
            payload['input'] = '总结这篇文章的内容' if tag == 4 else '按照简洁风格润色下这篇文档'
            page = f'intelligentAgent/AgentChat?type={tag}&activityId=NDI%3D&touchpoint=300300010032&fromActivity=true'
        else:
            page = 'workFlow?needBackBtn=true'
        headers = self.growth_headers()
        headers.update({'Accept': 'text/event-stream', 'X-YP-App-Version': '6.0.0',
                        'Referer': f'https://panservice.mail.wo.cn/h5/wocloud_ai_1/{page}&token={self.growth_token}'})
        for index in range(count):
            response = self.session.post('https://panservice.mail.wo.cn/wohome/ai/assistant/query',
                                         json=payload, headers=headers, stream=True, timeout=(10, 40))
            if response is None:
                self.log(f'个人成长季: {name} 无响应，停止此项')
                break
            try:
                if response.status_code != 200:
                    self.log(f'个人成长季: {name} HTTP {response.status_code}，停止此项')
                    break
                error = ''
                error_code = ''
                for line in response.iter_lines():
                    if not line:
                        continue
                    text = line.decode('utf-8', errors='replace').removeprefix('data:').strip()
                    if text == '[DONE]':
                        break
                    try:
                        item = json.loads(text)
                    except ValueError:
                        continue
                    if isinstance(item, dict):
                        meta = item.get('meta') or {}
                        code = str(meta.get('code', item.get('code', '')))
                        if code and code not in ('0', '0000', '200', '000000'):
                            error_code = code
                            error = str(meta.get('message') or item.get('message') or code)
                            break
                self.log(f'个人成长季: {name} {index + 1}/{count} ' + (f'返回 {error}' if error else '已提交，稍后回查进度'))
            finally:
                response.close()
            if error:
                if model_id != 2 or error_code != '0101005':
                    break
                progress = self.growth_request('/activity/aliai/growth/task/progress', {'activityId': 'NDI='})
                tasks = (progress.get('result') or {}).get('tasks') or []
                if str((progress.get('meta') or {}).get('code')) != '200' or len(tasks) <= 3:
                    self.log('个人成长季: 知识库进度回查失败，停止此项')
                    break
                done, limit = safe_int(tasks[3].get('doneCount')), safe_int(tasks[3].get('dailyLimit'))
                self.log(f'个人成长季: 知识库未生成回答，活动进度 {done}/{limit}')
                if done <= done_before or done >= limit:
                    break
                done_before = done
            if index + 1 < count:
                time.sleep(2)

    def growth_task(self, is_query_only=False):
        self.log('==== 云盘个人成长季 ====')
        activity_id = 'NDI='
        activity_code = 'ACT2026110214163743097c3ee33f4a1698197985eca90ad6'
        try:
            if not self.growth_login():
                return
            status = self.growth_request('/activity/activity-status', {'activityId': activity_id}, method='get')
            if str((status.get('meta') or {}).get('code')) != '200':
                self.log('个人成长季: 活动状态查询失败 ' + response_summary(status))
                return
            if (status.get('result') or {}).get('activityStatus') == 2:
                self.log('个人成长季: 活动已结束')
                return
            if not is_query_only:
                opened = self.growth_request('/activity/checkActivityStatus', {'activityId': activity_id}, method='get')
                if (opened.get('result') or {}).get('state') != 1:
                    activated = self.growth_request('/activity/task/activate',
                                                    {'activityId': activity_id, 'activityCode': activity_code})
                    if str((activated.get('meta') or {}).get('code')) != '200':
                        self.log('个人成长季: 开启失败 ' + response_summary(activated))
                        return
                inviter = os.getenv('aligrowthInviter', '').strip()
                if inviter:
                    inviter = parse_qs(urlparse(inviter).query).get('userId', [inviter])[0]
                    self.growth_request('/activity/invite/bind',
                                        {'activityId': activity_id, 'activityCode': activity_code, 'inviterUserId': inviter},
                                        sign_key='activity:isLand:invite')
            progress = self.growth_request('/activity/aliai/growth/task/progress', {'activityId': activity_id})
            tasks = (progress.get('result') or {}).get('tasks') or []
            if str((progress.get('meta') or {}).get('code')) != '200' or not tasks:
                self.log('个人成长季: 任务进度获取失败，停止任务 ' + response_summary(progress))
                return
            operations = [('AI对话', 0, 0), ('文档总结', 0, 4), ('文档润色', 0, 5), ('知识库提问', 2, 0)]
            for index, (name, model_id, tag) in enumerate(operations):
                if index >= len(tasks):
                    break
                task = tasks[index]
                done, limit = safe_int(task.get('doneCount')), safe_int(task.get('dailyLimit'))
                self.log(f'个人成长季: {name} {done}/{limit}')
                if not is_query_only and limit > done:
                    self.growth_ai_task(name, model_id, tag, min(limit - done, 5), done_before=done)
            if not is_query_only:
                fresh = self.growth_request('/activity/aliai/growth/task/progress', {'activityId': activity_id})
                for index, task in enumerate((fresh.get('result') or {}).get('tasks') or []):
                    if index < len(operations):
                        self.log(f"个人成长季回查: {operations[index][0]} {task.get('doneCount', 0)}/{task.get('dailyLimit', 0)}")
            counts = self.growth_request('/activity/lottery/lottery-times', {'activityId': activity_id}, method='get')
            count = max(0, safe_int(counts.get('result')))
            self.log(f'个人成长季: 剩余抽奖次数 {count}')
            if is_query_only:
                return
            for _ in range(count):
                draw = self.growth_request('/activity/lottery', {'activityId': activity_id, 'activityCode': activity_code},
                                           sign_key='activity:lottery')
                if str((draw.get('meta') or {}).get('code')) != '200':
                    self.log('个人成长季: 抽奖失败 ' + response_summary(draw))
                    break
                self.log('个人成长季: ' + str((draw.get('result') or {}).get('prizeName') or '未中奖'), notify=True)
                time.sleep(1.5)
        except Exception as e:
            self.log(f'个人成长季异常: {type(e).__name__}')

    def movie_request(self, token, path, payload=None, key=None, method='post'):
        headers = self.island_headers(token)
        headers['Referer'] = 'https://panservice.mail.wo.cn/h5/activitymobile/movieInvitation?activityId=MzQ%3D&touchpoint=300500030001&token=' + token
        body = dict(payload or {})
        if key:
            stamp = self.session.post('https://panservice.mail.wo.cn/activity/getTimestamp',
                                      json={'key': key}, headers=headers, timeout=20).json().get('result') or {}
            if not stamp.get('nonce') or stamp.get('timestamp') is None:
                self.log('电影活动: 获取签名时间戳失败')
                return {}
            body.update(activityId='MzQ=', nonce=stamp['nonce'], timestamp=stamp['timestamp'])
            body['sign'] = self.hometown_sign_payload(body)
        url = 'https://panservice.mail.wo.cn' + path
        if method == 'get':
            return self.session.get(url, params=body, headers=headers, timeout=20).json()
        return self.session.post(url, json=body, headers=headers, timeout=20).json()

    def movie_task(self, is_query_only=False):
        self.log('==== 联通请您看电影 ====')
        try:
            entry = self.openPlatLineNew('https://contact.bol.wo.cn/market')
            if not entry or not entry.get('ticket'):
                return
            stamp, seq = int(time.time()*1000), random.randint(100000, 189999)
            sign = hashlib.md5(f'HandheldHallAutoLogin{stamp}{seq}100002'.encode()).hexdigest()
            body = {'header': {'key': 'HandheldHallAutoLogin', 'resTime': stamp, 'reqSeq': seq,
                               'channel': '100002', 'version': '', 'sign': sign},
                    'body': {'clientId': '1001000165', 'ticket': entry['ticket']}}
            headers = {'User-Agent': ONLINE_UA, 'Content-Type': 'application/json',
                       'client-id': '1001001000', 'x-yp-client-id': '1001001000',
                       'origin': 'https://panservice.mail.wo.cn', 'x-requested-with': 'com.sinovatech.unicom.ui'}
            response = self.session.post('https://panservice.mail.wo.cn/wohome/dispatcher',
                                         data=json.dumps(body), headers=headers, timeout=20).json()
            token = ((response.get('RSP') or {}).get('DATA') or {}).get('token')
            if not token:
                self.log('电影活动: 云盘登录失败')
                return
            if is_query_only:
                self.log('电影活动: [查询模式] 登录成功，跳过领取、转存和抽奖')
                return
            status = self.movie_request(token, '/activity/movie/claim/status', key='activity:movie:activate')
            if str((status.get('meta') or {}).get('code')) == '200' and status.get('result') is True:
                self.log('电影活动: 会员卡已领取')
            else:
                claimed = self.movie_request(token, '/activity/movie/claim', key='activity:movie:activate')
                self.log('电影活动: 领取会员卡 ' + ('成功' if str((claimed.get('meta') or {}).get('code')) == '200' else response_summary(claimed)))
            time.sleep(1)
            result = self.movie_request(token, '/wohome/open/v1/queryCardContent', {'pageNo': 1, 'pageSize': 3})
            videos = (((result.get('result') or {}).get('data') or {}).get('videos') or [])
            for video in videos:
                self.movie_request(token, '/wohome/open/v1/judgeFileTransferStatus',
                                   {'fileUniqueValue': video.get('fileUniqueValue', '')})
                body = {k: video.get(k, '') for k in ('icron', 'fileSize', 'fileUniqueValue', 'fileDetailLink', 'subtitle', 'title')}
                body.update(clientId='1001000221', activityId='MzQ=', fileName=video.get('title', '影视内容'))
                moved = self.movie_request(token, '/wohome/open/v1/woFileTransfer', body)
                message = '成功' if str((moved.get('meta') or {}).get('code')) == '200' else response_summary(moved)
                self.log(f"电影活动: 转存 {video.get('title', '')[:30]} {message}")
                time.sleep(2)
            if videos:
                time.sleep(5)
            counts = self.movie_request(token, '/activity/lottery/lottery-times', {'activityId': 'MzQ='}, method='get')
            count = safe_int(counts.get('result'), 0)
            self.log(f'电影活动: 剩余抽奖次数 {count}')
            for _ in range(count):
                draw = self.movie_request(token, '/activity/lottery', key='activity:lottery')
                if str((draw.get('meta') or {}).get('code')) != '200':
                    self.log('电影活动: 抽奖失败 ' + response_summary(draw))
                    break
                prize = draw.get('result') or {}
                self.log(f"电影活动: 抽奖 {prize.get('prizeName', '未中奖')}", notify=True)
                time.sleep(1.5)
        except Exception as e:
            self.log(f'电影活动异常: {type(e).__name__}')

    def kcard_request(self, session, path, data=None):
        response = session.post('https://kapi.10010.com/kcard-anniversary/10th/lottery/act10684' + path,
                                data=data or {}, headers={'Content-Type': 'application/x-www-form-urlencoded',
                                'Origin': 'https://txwk.10010.com', 'Referer': 'https://txwk.10010.com/'}, timeout=20)
        result = response.json()
        if str(result.get('code')) != '00000':
            self.log(f'王卡周年: {path} {response_summary(result)}')
            return None
        return result.get('data') or {}

    def kcard_task(self, is_query_only=False):
        self.log('==== 王卡十周年 ====')
        raw = requests.Session()
        raw.verify = self.session.verify
        raw.trust_env = self.session._session.trust_env
        raw.proxies.update(self.session.proxies)
        raw.cookies.update(self.session.cookies)
        raw.headers.update({'User-Agent': 'Mozilla/5.0 (iPhone; CPU iPhone OS 16_6 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/15E148 unicom{version:iphone_c@13.0200};ltst;OSVersion/16.6',
                            'Accept': 'application/json, text/plain, */*'})
        raw = FailoverSession(raw, self)
        try:
            city = next((str(item.get('cityCode')) for item in self.city_info if item.get('cityCode')), '1')
            cookies = {'PvSessionId': datetime.now().strftime('%Y%m%d%H%M%S') + self.uuid.upper(),
                       'devicedId': self.uuid.upper(), 'c_mobile': self.account_mobile, 'u_account': self.account_mobile,
                       'c_version': 'iphone_c@13.0200', 'city': f'036|{city}|90063345|-99',
                       'ecs_token': self.ecs_token, 't3_token': self.t3_token, 'login_type': '01'}
            for key, value in cookies.items():
                raw.cookies.set(key, str(value or ''), domain='.10010.com')
            target = 'https://txwk.10010.com/KCard/wxCommon/goto_direct?state=KCARD_TENTH_ANNIVERSARY_INDEX&channel=st1&ADTAG=st1'
            raw.get('https://txwk.10010.com/KCardAuth/redirect', params={'redirectUrl': target},
                    headers={'Referer': 'https://txwk.10010.com/', 'Origin': 'https://txwk.10010.com'}, timeout=20)
            user = self.kcard_request(raw, '/user')
            if user is None:
                return
            self.log(f"王卡周年: 拾光豆 {user.get('leftBean', 0)}")
            if is_query_only:
                return
            calendar = self.kcard_request(raw, '/task/sign-calendar')
            if calendar is not None and not calendar.get('todaySigned'):
                sign = self.kcard_request(raw, '/task/complete', {'taskId': 'TASK_ID_SIGN', 'type': 1})
                if sign is not None:
                    self.log(f"王卡周年: 签到 +{sign.get('beanCount', 0)} 豆")
            tasks = self.kcard_request(raw, '/task/detail')
            for task in (tasks or {}).get('taskList', []):
                task_id = task.get('taskId')
                if task_id not in ('TASK_ID_BROWSE_RENEWAL', 'TASK_ID_BROWSE_ECOLOGY', 'TASK_ID_DOWNLOAD_APP'):
                    continue
                status = safe_int(task.get('status'), 0)
                for _ in range(2):
                    if status == 2:
                        break
                    done = self.kcard_request(raw, '/task/complete', {'taskId': task_id, 'type': 1 if status == 0 else 2})
                    if done is None:
                        break
                    if done.get('beanCount'):
                        self.log(f"王卡周年: {task.get('taskName', task_id)} +{done['beanCount']} 豆")
                        break
                    refreshed = self.kcard_request(raw, '/task/detail')
                    status = next((safe_int(t.get('status'), status) for t in (refreshed or {}).get('taskList', []) if t.get('taskId') == task_id), status)
            if not globalConfig.get('market_config', {}).get('run_draw', True):
                return
            user = self.kcard_request(raw, '/user')
            left = safe_int((user or {}).get('leftBean'), 0)
            for _ in range(max(0, safe_int(os.environ.get('DRAW_MAX', '25'), 25))):
                if left < 10:
                    break
                draw = self.kcard_request(raw, '/go')
                if draw is None:
                    break
                before, left = left, safe_int(draw.get('leftBean'), 0)
                for prize in draw.get('detail') or []:
                    self.log(f"王卡周年: {prize.get('prizeName', '未中奖')}，余 {left} 豆", notify=True)
                if left == before:
                    self.log('王卡周年: 余豆未变化，停止抽奖')
                    break
        except Exception as e:
            self.log(f'王卡周年异常: {type(e).__name__}')
        finally:
            raw.close()

    def customer_day_headers(self, token, path=None):
        headers = {
            'User-Agent': 'Mozilla/5.0 (iPhone; CPU iPhone OS 16_6 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/15E148 unicom{version:iphone_c@13.0100};ltst;OSVersion/16.6',
            'Accept': 'application/json, text/plain, */*',
            'Content-Type': 'application/x-www-form-urlencoded',
            'Origin': 'https://c.10010.com', 'Referer': 'https://c.10010.com/',
            'client_id': 'webApp', 'client_secret': 'webApp', 'member_code': token,
        }
        if path:
            stamp = str(int(time.time() * 1000))
            parts = path.rstrip('/').split('/')
            prefix = '' if 'api-' in parts[-2] else parts[-2]
            headers.update({
                'Content-Type': 'application/json', 'Authorization': 'bearer ' + token,
                'teatime': stamp,
                'tea': hashlib.sha256((prefix + parts[-1] + stamp + token).encode()).hexdigest(),
            })
        return headers

    def customer_day_post(self, token, path, payload):
        try:
            response = self.session.post(
                'https://c.10010.com/ocp' + path, json=payload,
                headers=self.customer_day_headers(token, path), timeout=15, allow_replay=False,
            )
            data = response.json() if response is not None else None
            return data if isinstance(data, dict) else None
        except Exception as e:
            self.log(f'客户日: {path.rsplit("/", 1)[-1]} 请求失败 {type(e).__name__}')
            return None

    def customer_day_login(self):
        city = next((str(item.get('cityCode')) for item in self.city_info if item.get('cityCode')), '1')
        cookie = (f'PvSessionId={datetime.now().strftime("%Y%m%d%H%M%S")}{self.uuid};'
                  f'c_mobile={self.account_mobile};c_version=iphone_c@13.0100;'
                  f'city=036|{city}|90063345|-99;devicedId={self.uuid};'
                  f'ecs_token={self.ecs_token};t3_token={getattr(self, "t3_token", "")}')
        response = self.session.get(
            'https://m.client.10010.com/mobileService/openPlatform/openPlatLine.htm',
            params={'to_url': 'https://club.10010.com/index.html'},
            headers={'User-Agent': self.customer_day_headers('')['User-Agent'], 'Cookie': cookie},
            allow_redirects=False, timeout=15,
        )
        location = response.headers.get('Location', '') if response is not None else ''
        ticket = parse_qs(urlparse(location).query).get('ticket', [''])[0]
        if not ticket:
            self.log('客户日: 未取得活动票据')
            return ''
        response = self.session.post(
            'https://c.10010.com/ocp/api-auth/oauth/woapp/login',
            data={'ticket': ticket, 'channel': 'woapp'}, headers=self.customer_day_headers(''), timeout=15,
        )
        result = response.json() if response is not None else {}
        token = (result.get('data') or {}).get('accesstoken', '')
        if not token:
            self.log('客户日: 活动登录失败')
        return token

    def customer_day_play(self, token, play_day):
        result = self.customer_day_post(token, '/api-lucky/activity/11/playStart',
                                        {'act_id': 784, 'ap_id': '2120723737648041984'})
        if not result or str(result.get('code')) != '0':
            self.log(f'客户日: 开始翻牌失败 {(result or {}).get("msg", "响应未知")}')
            return False
        data = result.get('data') or {}
        venue = data.get('venue') or {}
        cards = data.get('cardList') or venue.get('cardList')
        session_id = data.get('playSessionId') or venue.get('playSessionId')
        if not isinstance(cards, list) or not cards or not session_id:
            self.log('客户日: 缺少卡牌或游戏会话，停止结算')
            return False
        groups = {}
        for index, card in enumerate(cards):
            if not isinstance(card, dict) or not card.get('key'):
                self.log('客户日: 卡牌数据不完整，停止结算')
                return False
            groups.setdefault(str(card['key']), []).append(index)
        if any(len(indexes) % 2 for indexes in groups.values()):
            self.log('客户日: 卡牌无法完整配对，停止结算')
            return False
        flip_times = []
        for indexes in groups.values():
            for _ in indexes:
                flip_times.append(int(time.time() * 1000))
                time.sleep(random.uniform(0.4, 0.8))
        result = self.customer_day_post(token, '/api-lucky/activity/11/playSubmit', {
            'act_id': 784, 'ap_id': '2120723737648041984', 'playDay': play_day,
            'playSessionId': session_id, 'flipTimes': sorted(flip_times),
        })
        if result and str(result.get('code')) == '0':
            self.log(f'客户日: 翻牌通关，用时 {(result.get("data") or {}).get("playCostTime", "?")} 秒')
            return True
        self.log(f'客户日: 翻牌结算未确认 {(result or {}).get("msg", "响应未知")}')
        return False

    def customer_day_key(self, token):
        result = self.customer_day_post(token, '/api-lucky/activity/createKey',
                                       {'apId': '2120723737648041984', 'code': token})
        return result.get('msg', '') if result and str(result.get('code')) == '0' else ''

    def customer_day_draw_count(self, token):
        key = self.customer_day_key(token)
        if not key:
            return -1
        result = self.customer_day_post(token, '/api-lucky/winAward/getLeaveDrawLottery',
                                       {'act_id': '784', 'ap_id': '2120723737648041984', 'code': key})
        if not result or str(result.get('code')) != '0':
            return -1
        return safe_int((result.get('data') or {}).get('leaveCount'), -1)

    def customer_day_task(self, is_query_only=False):
        if datetime.now().strftime('%Y%m') != '202611':
            return
        self.log('==== 11月客户日 ====')
        try:
            token = self.customer_day_login()
            if not token:
                return
            result = self.customer_day_post(token, '/api-lucky/activity/11/init',
                                           {'act_id': '784', 'ap_id': '2120723737648041984'})
            if not result or str(result.get('code')) != '0':
                self.log(f'客户日: 活动不可用 {(result or {}).get("msg", "响应未知")}')
                return
            data = result.get('data') or {}
            venue = data.get('venue') or data
            play_day = venue.get('playDay') or datetime.now().strftime('%Y-%m-%d')
            attempts = (venue.get('uvipInfo') or {}).get('playNum') if venue.get('first') is True else venue.get('playNumLeft')
            count = self.customer_day_draw_count(token)
            self.log(f'客户日: 挑战次数 {attempts if attempts is not None else "未知"}，抽奖次数 {count if count >= 0 else "查询失败"}')
            if is_query_only:
                return
            if attempts is None or safe_int(attempts, 0) > 0:
                self.customer_day_play(token, play_day)
            result = self.customer_day_post(token, '/api-lucky/activity/11/invitation',
                                           {'act_id': '784', 'ap_id': '2120723737648041984', 'playDay': play_day})
            self.log('客户日: 分享次数领取成功' if result and str(result.get('code')) == '0' and result.get('msg') == '成功'
                     else '客户日: 分享次数未增加或已达上限')
            story = os.environ.get('UNICOM_CUSTOMER_STORY', '').strip()
            if story:
                result = self.customer_day_post(token, '/api-lucky/activity/11/writeStory', {
                    'act_id': '784', 'ap_id': '2120723737648041984', 'storyContent': story,
                    'account': '', 'isAgreePublish': '0', 'isNotice': '0',
                })
                if result and str(result.get('code')) == '0':
                    first = bool((result.get('data') or {}).get('first'))
                    self.log('客户日: 投稿首次奖励已领取' if first else '客户日: 已投稿，无重复奖励')
                else:
                    self.log('客户日: 投稿结果未确认')
            if not globalConfig.get('market_config', {}).get('run_draw', True):
                return
            for _ in range(30):
                before = self.customer_day_draw_count(token)
                if before <= 0:
                    break
                key = self.customer_day_key(token)
                if not key:
                    break
                result = self.customer_day_post(token, '/api-lucky/winAward/drawLottery',
                                               {'act_id': '784', 'ap_id': '2120723737648041984', 'code': key})
                if not result:
                    self.log('客户日: 抽奖结果未知，停止继续请求')
                    break
                prize = result.get('data')
                message = str(result.get('msg') or '')
                if str(result.get('code')) == '0' and isinstance(prize, dict):
                    self.log(f'客户日: {prize.get("la_name") or prize.get("name") or "本次未中奖"}', notify=True)
                elif '未中奖' in message or '遗憾' in message:
                    self.log('客户日: 本次未中奖')
                else:
                    self.log(f'客户日: 抽奖未确认 {message}')
                    break
                time.sleep(1)
                after = self.customer_day_draw_count(token)
                if after < 0 or after >= before:
                    self.log('客户日: 剩余次数未确认减少，停止抽奖')
                    break
        except Exception as e:
            self.log(f'客户日异常: {type(e).__name__}')

    def island_headers(self, token):
        return {
            "User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 16_6 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) LianTongYunPan/6.0.0 (iPhone; iOS 16.6)",
            "Accept": "application/json, text/plain, */*",
            "Content-Type": "application/json",
            "X-YP-GRAY-FLAG": "undefined",
            "requestTime": str(int(time.time() * 1000)),
            "clientId": "1001000165", "X-YP-Client-Id": "1001000165",
            "Access-Token": token, "X-YP-Access-Token": token, "token": token,
            "X-SH-Access-Token": "", "source-type": "woapi",
            "Origin": "https://panservice.mail.wo.cn",
            "Referer": f"https://panservice.mail.wo.cn/h5/activitymobile/cmf2026/home?activityId=NDA%3D&touchpoint=300300010005&token={token}",
        }

    def island_request(self, token, path, payload=None, key=None, method="post"):
        headers = self.island_headers(token)
        body = dict(payload or {})
        if key:
            result = self.session.post(
                "https://panservice.mail.wo.cn/activity/getTimestamp",
                json={"key": key}, headers=headers, timeout=20,
            ).json()
            stamp = result.get("result") or {}
            if not stamp.get("nonce") or stamp.get("timestamp") is None:
                self.log("海岛逐浪: 获取签名时间戳失败")
                return {}
            body.update({"activityId": ISLAND_ACTIVITY_ID, "nonce": stamp["nonce"], "timestamp": stamp["timestamp"]})
            body["sign"] = self.hometown_sign_payload(body)
        url = "https://panservice.mail.wo.cn" + path
        if method == "get":
            return self.session.get(url, params=body, headers=headers, timeout=20).json()
        return self.session.post(url, json=body, headers=headers, timeout=20).json()

    def island_ai_video(self, token):
        result = self.island_request(token, "/api-user/api/user/ticket")
        ticket = (result.get("result") or {}).get("ticket")
        if not ticket:
            self.log("海岛逐浪: AI入戏未获取到登录凭据")
            return
        base = "https://mgcact.api.mgtv.com"
        headers = {
            "User-Agent": self.island_headers(token)["User-Agent"],
            "Accept": "application/json, text/plain, */*", "Content-Type": "application/json",
            "Origin": "https://pop.mgtv.com", "Referer": "https://pop.mgtv.com/",
            "sec-fetch-site": "same-site", "sec-fetch-dest": "empty", "sec-fetch-mode": "cors",
            "accept-language": "zh-CN,zh-Hans;q=0.9",
        }
        login = self.session.get(base + "/api/cu/login", params={"ticket": ticket, "t": int(time.time() * 1000)}, headers=headers, timeout=30).json()
        mgtv_ticket = (login.get("data") or {}).get("ticket")
        if not mgtv_ticket:
            self.log(f"海岛逐浪: AI入戏登录失败 {response_summary(login)}")
            return
        self.session.get(base + "/api/cu/popup/check", params={"ticket": mgtv_ticket, "t": int(time.time() * 1000)}, headers=headers, timeout=30)

        def submit():
            return self.session.post(base + "/api/cu/video/template/submit", json={
                "ticket": mgtv_ticket, "t": int(time.time() * 1000),
                "templateId": "2097593536866250752", "index": 0,
                "imgUrl": "pKPC6_6Z2fplLfkZ/vMTfjpZKo/VOKdkYe5CIZtnnkh1R1BrpUdK+X6YenhkNURCorNuZf",
            }, headers=headers, timeout=30).json()

        result = submit()
        if not (result.get("data") or {}).get("taskId") and "权益扣减失败" in str(result.get("msg", "")):
            grant = self.session.get(base + "/api/cu/offlineSubscribe", params={"ticket": mgtv_ticket, "t": int(time.time() * 1000)}, headers=headers, timeout=30).json()
            if (grant.get("data") or {}).get("success") == 1:
                time.sleep(10)
                result = submit()
            else:
                self.log(f"海岛逐浪: AI入戏权益未满足 {response_summary(grant)}")
                return
        if (result.get("data") or {}).get("taskId"):
            self.log("海岛逐浪: AI入戏制作已提交")
        else:
            self.log(f"海岛逐浪: AI入戏未完成 {response_summary(result)}")

    def island_task(self, token):
        self.log("==== 云盘海岛逐浪应援 ====")
        activity = {"activityId": ISLAND_ACTIVITY_ID}
        try:
            status = self.island_request(token, "/activity/activity-status", activity, method="get")
            if (status.get("result") or {}).get("activityStatus") != 1:
                self.log("海岛逐浪: 活动未开放，跳过")
                return
            activated = self.island_request(token, "/activity/task/activate", activity)
            if str((activated.get("meta") or {}).get("code")) != "200":
                self.log(f"海岛逐浪: 激活失败 {response_summary(activated.get('meta') or activated)}")
                return
            progress = self.island_request(token, "/activity/user/levelProgress", activity)
            level = (progress.get("result") or {}).get("maxPassLevel")
            if level is None or safe_int(level) < 2:
                bind = self.island_request(token, "/activity/user/bindInfo", activity, method="get")
                poster = bind.get("result") or {}
                if not poster.get("fid"):
                    posters = self.island_request(token, "/activity/poster/list", activity, method="get").get("result") or []
                    poster = posters[0] if posters else {}
                if poster.get("fid"):
                    moved = self.island_request(token, "/wohome/open/v1/ai/moveFile2Person", {
                        **activity, "fids": [poster["fid"]], "taskType": 10, "fileType": 2,
                        "fileName": poster.get("fileName") or f"披荆斩棘2026-{poster.get('targetName') or '哥哥'}.jpg",
                        "directoryId": 0, "additionalParams": {"aiHeaderSubType": 0},
                    })
                    self.log(f"海岛逐浪: 海报转存 {response_summary(moved.get('meta') or moved)}")
            panel = self.island_request(token, "/activity/islandWaves/task2/checkin/panel", {"month": datetime.now().strftime("%Y-%m")}, key="activity:island:activate")
            if str((panel.get("meta") or {}).get("code")) == "200":
                if (panel.get("result") or {}).get("canCheckinToday"):
                    signed = self.island_request(token, "/activity/islandWaves/task2/checkin/submit", key="activity:island:activate")
                    self.log(f"海岛逐浪: 签到 {response_summary(signed.get('meta') or signed)}", notify=True)
                else:
                    self.log("海岛逐浪: 今日已签到")
            try:
                self.island_ai_video(token)
            except Exception as e:
                self.log(f"海岛逐浪: AI入戏异常 {type(e).__name__}")
            times = self.island_request(token, "/activity/lottery/lottery-times", activity, method="get")
            count = safe_int(times.get("result"))
            self.log(f"海岛逐浪: 剩余抽奖次数 {count}")
            for _ in range(count):
                result = self.island_request(token, "/activity/lottery", key="activity:lottery")
                if str((result.get("meta") or {}).get("code")) != "200":
                    self.log(f"海岛逐浪: 抽奖失败 {response_summary(result.get('meta') or result)}")
                    break
                self.log(f"海岛逐浪: 抽奖获得 {(result.get('result') or {}).get('prizeName', '未知奖品')}", notify=True)
                time.sleep(1.5)
        except Exception as e:
            self.log(f"海岛逐浪: 请求异常 {type(e).__name__}")

    # ============ 云盘家乡打卡活动 ============
    def hometown_aes_encrypt(self, plaintext, key, iv=HOMETOWN_AES_IV):
        cipher = AES.new(key.encode(), AES.MODE_CBC, iv.encode())
        return base64.b64encode(cipher.encrypt(pad(plaintext.encode(), AES.block_size, style="pkcs7"))).decode()

    def hometown_headers(self, token, extra=None):
        headers = {
            "User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 16_6 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) LianTongYunPan/5.1.0 (iPhone; iOS 16.6)",
            "source-type": "woapi",
            "sec-fetch-site": "same-origin",
            "sec-fetch-mode": "cors",
            "sec-fetch-dest": "empty",
            "clientId": "1001000165",
            "X-YP-Client-Id": "1001000165",
            "X-YP-Access-Token": token,
            "token": token,
            "X-SH-Access-Token": "",
            "X-YP-GRAY-FLAG": "undefined",
            "requestTime": str(int(time.time() * 1000)),
            "Accept-Language": "zh-CN,zh-Hans;q=0.9",
        }
        if extra:
            headers.update(extra)
        return headers

    def hometown_sign_payload(self, payload, secret=HOMETOWN_LOTTERY_SECRET):
        parts = []
        for k in sorted(payload.keys()):
            if k == "sign":
                continue
            v = payload[k]
            if v is None:
                continue
            trimmed = str(v).strip()
            if trimmed == "":
                continue
            parts.append(f"{k}={trimmed}")
        raw = "&".join(parts) + f"&secret={secret}"
        return hmac.new(secret.encode(), raw.encode(), hashlib.sha256).hexdigest()

    def hometown_get_activity_timestamp(self, token, key="activity:lottery"):
        try:
            res = self.session.post(
                "https://panservice.mail.wo.cn/activity/getTimestamp",
                headers=self.hometown_headers(token),
                json={"key": key},
                timeout=15,
            ).json()
            if (res.get("meta") or {}).get("code") == "200":
                return res.get("result") or {}
            self.log(f"家乡打卡: 获取时间戳失败 {(res.get('meta') or {}).get('message', '未知')}")
        except Exception as e:
            self.log(f"家乡打卡: 获取时间戳异常 {e}")
        return None

    def hometown_query_location(self, token):
        mobile = self.account_mobile
        if not token or not mobile:
            self.log("家乡打卡: 查询归属地失败，Token或手机号为空")
            return None, None
        try:
            encrypted_mobile = self.hometown_aes_encrypt(str(mobile), HOMETOWN_MOBILE_KEY)
            res = self.session.post(
                "https://panservice.mail.wo.cn/api-user/user/info/query",
                headers=self.hometown_headers(token, {"X-SH-Access-Token": ""}),
                json={"mobile": encrypted_mobile},
                timeout=15,
            ).json()
            if (res.get("meta") or {}).get("code") == "200":
                result = res.get("result") or {}
                province_code = result.get("provinceCode", "")
                province_name = result.get("provinceName", "")
                if province_code:
                    self.log(f"家乡打卡: 归属地 {province_name}({province_code})")
                    return province_code, province_name
                self.log("家乡打卡: 归属地查询失败，无省份信息")
            else:
                self.log(f"家乡打卡: 归属地查询失败 {(res.get('meta') or {}).get('message', '未知')}")
        except Exception as e:
            self.log(f"家乡打卡: 查询归属地出错 {e}")
        return None, None

    def hometown_get_base_ticket(self, token):
        try:
            res = self.session.post(
                "https://panservice.mail.wo.cn/api-user/api/user/ticket",
                headers=self.hometown_headers(token, {
                    "accesstoken": token, "access-token": token,
                    "app-type": "unicom", "X-CM-SERVICE": "PHONE",
                    "X-YP-Open-Version": "v1.0", "Accept": "*",
                }),
                json={},
                timeout=15,
            ).json()
            ticket = (res.get("result") or {}).get("ticket")
            if not ticket:
                self.log(f"家乡打卡: 获取云盘基础Ticket失败 {response_summary(res)}")
            return ticket or ""
        except Exception as e:
            self.log(f"家乡打卡: 获取Ticket异常 {e}")
            return ""

    def hometown_open_activity(self, token, ticket, province_code, province_name):
        if not token or not province_code or not province_name:
            self.log("家乡打卡: 开启活动失败，Token或归属地信息不完整")
            return False
        mobile = self.account_mobile
        referer = (
            f"https://panservice.mail.wo.cn/h5/activitymobile/fileUploadActive?touchpoint=300200030001&type=06"
            f"&ticket={ticket}&version=iphone_c%4012.0801&timestamp={int(time.time() * 1000)}"
            f"&desmobile={mobile}&num=0&postage=01addda9786dc7eb5ca0eacd9acd664a"
            f"&activityId={HOMETOWN_OPEN_ACTIVITY_ID}&clientid=1001000003&userNumber={mobile}"
        )
        try:
            res = self.session.post(
                "https://panservice.mail.wo.cn/activity/openActivity",
                headers=self.hometown_headers(token, {"Referer": referer}),
                json={"activityId": HOMETOWN_LOTTERY_ACTIVITY_ID, "provinceCode": province_code, "provinceName": province_name},
                timeout=15,
            ).json()
            msg = res.get("msg") or (res.get("meta") or {}).get("message") or "响应未包含业务状态"
            self.log(f"家乡打卡: 开启结果 {msg}")
            return str((res.get("meta") or {}).get("code")) == "200"
        except Exception as e:
            self.log(f"家乡打卡: 开启活动出错 {e}")
            return False

    def hometown_ensure_material(self):
        # 服务端不校验图片内容/大小 (实测 8 字节伪JPEG即返回上传成功),
        # 故内置一个最小合法 JPEG 字节, 无需任何外部下载或素材文件。
        if os.path.exists(HOMETOWN_MATERIAL_PATH) and os.path.getsize(HOMETOWN_MATERIAL_PATH) > 8:
            return True
        try:
            with open(HOMETOWN_MATERIAL_PATH, "wb") as f:
                f.write(HOMETOWN_MATERIAL_BYTES)
            return True
        except Exception as e:
            self.log(f"家乡打卡: 素材写入失败 {e}")
            return False

    def hometown_upload(self, token):
        self.hometown_uploaded_files = []
        if not self.hometown_ensure_material():
            self.log("家乡打卡: 上传失败，素材文件不存在且下载失败")
            return False
        if not token:
            self.log("家乡打卡: 上传失败，Token为空")
            return False
        try:
            t_ = str(int(time.time() * 1000))
            fsize = os.path.getsize(HOMETOWN_MATERIAL_PATH)
            batch_no = datetime.now().strftime("%Y%m%d%H%M%S")
            file_info_plain = (
                '{"spaceType":"0","directoryId":"0","batchNo":"' + batch_no +
                '","fileName":"8648","fileSize":' + str(fsize) + ',"fileType":"1"}'
            )
            file_info = self.hometown_aes_encrypt(file_info_plain, token[:16].ljust(16)[:16])
            rs = "".join(random.choices("abcdefghijklmnopqrstuvwxyz0123456789", k=6))
            unique_id = f"{t_}_{rs}"
            with open(HOMETOWN_MATERIAL_PATH, "rb") as fh:
                files = {
                    "uniqueId": (None, unique_id),
                    "accessToken": (None, token),
                    "fileName": (None, "8648"),
                    "psToken": (None, "undefined"),
                    "fileSize": (None, str(fsize)),
                    "totalPart": (None, "1"),
                    "partSize": (None, str(fsize)),
                    "partIndex": (None, "1"),
                    "channel": (None, "wocloud"),
                    "directoryId": (None, "0"),
                    "fileInfo": (None, file_info),
                    "file": ("8648", fh, "image/jpeg"),
                }
                r = self.session.post(
                    "https://du.smartont.net:8443/openapi/client/upload2C",
                    files=files,
                    headers={
                        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/135.0.0.0 Safari/537.36 Edg/135.0.0.0",
                        "Accept-Encoding": "gzip, deflate, br, zstd",
                        "origin": "https://pan.wo.cn",
                        "referer": "https://pan.wo.cn/",
                        "accept-language": "zh-CN,zh;q=0.9",
                        "sec-fetch-site": "same-site",
                        "sec-fetch-mode": "cors",
                        "sec-fetch-dest": "empty",
                    },
                    timeout=60,
                    verify=False,
                )
            try:
                result = r.json()
            except ValueError:
                self.log(f"家乡打卡: 文件上传 HTTP {r.status_code}，返回非JSON")
                return False
            code = str(result.get("code", (result.get("meta") or {}).get("code", "")))
            success = r.status_code == 200 and code in ("0000", "0", "200")
            fid = (result.get("data") or {}).get("fid")
            if success and fid:
                self.hometown_uploaded_files.append({"id": fid, "type": "1"})
            self.log(f"家乡打卡: 文件上传 {'成功' if success else '失败'} {response_summary(result)}")
            return success
        except Exception as e:
            self.log(f"家乡打卡: 文件上传失败 {e}")
            return False

    def hometown_lottery(self, token):
        if not token:
            return
        ts_info = self.hometown_get_activity_timestamp(token)
        if not ts_info:
            self.log("家乡打卡: 抽奖失败，无法获取时间戳")
            return
        payload = {
            "activityId": HOMETOWN_LOTTERY_ACTIVITY_ID,
            "nonce": ts_info.get("nonce", ""),
            "timestamp": ts_info.get("timestamp", 0),
        }
        payload["sign"] = self.hometown_sign_payload(payload)
        try:
            res = self.session.post(
                "https://panservice.mail.wo.cn/activity/lottery",
                headers=self.hometown_headers(token),
                json=payload,
                timeout=15,
            ).json()
            if (res.get("meta") or {}).get("code") == "200":
                result = res.get("result") or {}
                prize = result.get("prizeName", "未获取到奖品信息")
                self.log(f"家乡打卡: 抽奖结果 {prize}", notify=True)
                times = result.get("lotteryTimes", 0)
                if times and int(times) > 0:
                    self.log(f"家乡打卡: 剩余抽奖次数 {times}")
            else:
                self.log(f"家乡打卡: 抽奖失败 {(res.get('meta') or {}).get('message', '未知错误')}")
        except Exception as e:
            self.log(f"家乡打卡: 抽奖出错 {e}")

    def hometown_cleanup_uploaded(self):
        # Only delete file IDs returned by this run's upload.
        try:
            matched = getattr(self, "hometown_uploaded_files", [])
            if matched:
                deleted = self.delete_root_files_cloud(matched, "0")
                self.log(f"家乡打卡: 已清理本次上传文件 {deleted} 个")
                self.hometown_uploaded_files = []
        except Exception as e:
            self.log(f"家乡打卡: 清理上传文件异常 {e}")

    def hometown_task(self, token):
        self.log("==== 云盘家乡打卡 ====")
        province_code, province_name = self.hometown_query_location(token)
        if not province_code:
            return
        ticket = self.hometown_get_base_ticket(token)
        if not self.hometown_open_activity(token, ticket, province_code, province_name):
            return
        self.log("家乡打卡: 开始文件上传...")
        uploaded = self.hometown_upload(token)
        time.sleep(5)
        self.hometown_lottery(token)
        if uploaded:
            self.hometown_cleanup_uploaded()

    def getTicketByNative_sec(self):
        for attempt in range(1, 4):
            try:
                url = f"https://m.client.10010.com/edop_ng/getTicketByNative?token={self.ecs_token}&appId=edop_unicom_3a6cc75a"
                city_code = ""
                cookie_str = f"PvSessionId={datetime.now().strftime('%Y%m%d%H%M%S')}{self.unicomTokenId};c_mobile={self.account_mobile}; c_version=iphone_c@11.0800; city=036|{city_code}|90063345|-99;devicedId={self.unicomTokenId}; ecs_token={self.ecs_token};t3_token="
                headers = {
                    "Cookie": cookie_str,
                    "Accept": "*/*",
                    "Connection": "keep-alive",
                    "Content-Type": "application/x-www-form-urlencoded",
                    "User-Agent": "ChinaUnicom4.x/12.3.1 (com.chinaunicom.mobilebusiness; build:77; iOS 16.6.0) Alamofire/4.7.3 unicom{version:iphone_c@12.0301}",
                    "Accept-Language": "zh-Hans-CN;q=1.0"
                }
                res = self.session.get(url, headers=headers, timeout=10)
                if res.status_code != 200:
                    self.log(f"安全管家: getTicketByNative_sec http请求失败 {res.status_code}")
                    return
                try:
                    result = res.json()
                except:
                    self.log(f"安全管家: getTicketByNative_sec json解析失败: {res.text[:100]}")
                    return
                self.sec_ticket1 = result.get('ticket')
                if self.sec_ticket1:
                    return
                else:
                    self.log(f"安全管家: getTicketByNative_sec 失败 - {result}")
            except Exception as e:
                err_msg = str(e)
                if attempt < 3 and os.environ.get("UNICOM_PROXY_API") and ("Max retries exceeded" in err_msg or "timed out" in err_msg.lower() or "connection" in err_msg.lower() or "SOCKS" in err_msg):
                    self.log(f"安全管家: getTicketByNative_sec 第{attempt}次异常触发故障转移: {err_msg}")
                    self.failover_proxy()
                    continue
                self.log(f"安全管家: getTicketByNative_sec 第{attempt}次重试 - 异常: {e}")
                time.sleep(2)

    def getAuthToken_sec(self):
        if not getattr(self, 'sec_ticket1', None):
            self.log("安全管家 getAuthToken_sec 缺少 ticket1，跳过")
            return
        try:
            url = "https://uca.wo116114.com/api/v1/auth/ticket?product_line=uasp&entry_point=h5&entry_point_id=edop_unicom_3a6cc75a"
            headers = {
                "User-Agent": "ChinaUnicom4.x/12.3.1 (com.chinaunicom.mobilebusiness; build:77; iOS 16.6.0) Alamofire/4.7.3 unicom{version:iphone_c@12.0301}",
                "Content-Type": "application/json",
                "clientType": "uasp_unicom_applet"
            }
            data = { "productId": "", "type": 1, "ticket": self.sec_ticket1 }
            res = self.session.post(url, json=data, headers=headers).json()
            if res.get('data'):
                self.sec_token = res['data'].get('access_token')
            else:
                self.log(f"安全管家: getAuthToken_sec 失败 - {res}")
        except Exception as e:
            self.log(f"安全管家: getAuthToken_sec 异常: {e}")

    def getTicketForJF_sec(self):
        token = getattr(self, 'sec_wx_token', '') or getattr(self, 'sec_token', '')
        if not token:
            self.log("安全管家 getTicketForJF_sec 缺少 token，跳过")
            return
        try:
            url1 = "https://uca.wo116114.com/api/v1/auth/getTicket?product_line=uasp&entry_point=h5&entry_point_id=edop_unicom_3a6cc75a"
            headers1 = {
                "User-Agent": "ChinaUnicom4.x/12.3.1 (com.chinaunicom.mobilebusiness; build:77; iOS 16.6.0) Alamofire/4.7.3 unicom{version:iphone_c@12.0301}",
                "Content-Type": "application/json",
                "auth-sa-token": token,
                "clientType": "uasp_unicom_applet"
            }
            data1 = { "productId": "91311616", "phone": self.account_mobile }
            if getattr(self, 'sec_wx_token', ''):
                headers1.update(self.sec_wx_headers())
            res1 = self.session.post(url1, json=data1, headers=headers1).json()
            if res1.get('data'):
                self.sec_ticket = res1['data'].get('ticket')
            else:
                self.log("安全管家获取积分票据失败")
                return
            url2 = "https://m.jf.10010.com/jf-external-application/page/query"
            headers2 = {
                "User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 16_6 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/15E148 unicom{version:iphone_c@12.0301};ltst;OSVersion/16.6",
                "partnersid": "1702",
                "ticket": unquote(self.sec_ticket),
                "clienttype": "uasp_unicom_applet",
            }
            if hasattr(self, 'sec_jeaId'):
                headers2["Cookie"] = f"_jea_id={self.sec_jeaId}"
            if getattr(self, 'sec_jf_request_id', ''):
                headers2['jfRequestId'] = self.sec_jf_request_id
            res2 = self.session.post(url2, json={"activityId": "s768585605959178240", "partnersId": "1702"}, headers=headers2, timeout=10)
            for cookie in self.session.cookies:
                if cookie.name == '_jea_id':
                    self.sec_jeaId = cookie.value
            if 'Set-Cookie' in res2.headers:
                match = re.search(r'_jea_id=([^;]+)', res2.headers['Set-Cookie'])
                if match:
                    self.sec_jeaId = match.group(1)
        except Exception as e:
            self.log(f"安全管家: getTicketForJF_sec 异常: {e}")

    def get_secret_key_sec(self, silent=False):
        if getattr(self, 'sec_secretKey', None):
            return self.sec_secretKey
        if not getattr(self, 'sec_ticket', None):
            return None
        headers = self._sec_jf_headers()
        try:
            res = self.session.get("https://m.jf.10010.com/jf-external-application/jftask/getSecretKey", headers=headers, timeout=10).json()
            secret = res.get('data', {}).get('secretKey')
            if res.get('code') == '0000' and secret:
                self.sec_secretKey = secret.encode('utf-8')
                if not silent:
                    self.log("secretKey 获取成功")
                return self.sec_secretKey
            self.log(f"安全管家: getSecretKey 失败: {res}")
        except Exception as e:
            self.log(f"安全管家: getSecretKey 异常: {e}")
        return None

    def build_signature_headers_sec(self):
        secret_key = self.get_secret_key_sec()
        if not secret_key:
            return {}
        request_ts = str(round(time.time() * 1000))
        nonce = ''.join(random.choices('0123456789abcdefghijklmnopqrstuvwxyz', k=8))
        signature = hmac.new(
            secret_key, f"{nonce}{request_ts}".encode('utf-8'), hashlib.sha256,
        ).hexdigest()
        return {
            'x-request-timestamp': request_ts,
            'x-request-nonce': nonce,
            'x-request-signature': signature,
        }

    def sec_uca_post(self, url_path, body, client_type=None):
        try:
            headers = {
                "clientType": "uasp_unicom_applet",
                "auth-sa-token": self.sec_token,
                "Content-Type": "application/json",
                "Accept": "*",
                "User-Agent": "ChinaUnicom4.x/12.3.1 (com.chinaunicom.mobilebusiness; build:77; iOS 16.6.0) Alamofire/4.7.3 unicom{version:iphone_c@12.0301}"
            }
            if getattr(self, 'sec_wx_token', ''):
                headers.update(self.sec_wx_headers())
            if client_type:
                headers['clientType'] = client_type
            return self.session.post(url_path, json=body, headers=headers, timeout=10).json()
        except Exception as e:
            self.log(f"安全管家: uca_post 异常: {e}")
            return None

    def addToBlacklist_sec(self):
        url = "https://uca.wo116114.com/sjgj/woAssistant/umm/configs/v1/config?product_line=uasp&entry_point=h5&entry_point_id=wxdefbc1986dc757a6"
        self.sec_uca_post(url, {
            "productId": "91311621853", "blacklistSource": 0, "operationType": 0, "type": 1,
            "contents": [{"contentTag": "", "content": "13088330789"}]
        })
        time.sleep(2)
        self.sec_uca_post(url, {
            "productId": "91311621853", "type": 1, "operationType": 1,
            "contents": [{"contentTag": "疑似诈骗", "content": "13088330789", "nickname": "", "configTime": None}]
        })

    def sec_wx_headers(self):
        token = getattr(self, 'sec_wx_token', '')
        headers = {'Content-Type': 'application/json', 'token': token, 'auth-sa-token': token,
                   'Authorization': token, 'clientType': 'wxMini',
                   'User-Agent': COMMON_CONSTANTS['UA'],
                   'Referer': 'https://servicewechat.com/wx1e83eef922822ee0/255/page-frame.html'}
        if getattr(self, 'sec_jf_request_id', ''):
            headers['Jf-RequestId'] = self.sec_jf_request_id
        return headers

    def sec_get_jf_request_id(self):
        self.sec_jf_request_id = ''
        if not getattr(self, 'sec_wx_token', ''):
            return False
        stamp = str(int(time.time() * 1000))
        appid, user, secret = 'yhs2025267d68f887f7109193cloud01', 'jifenyunhanshu', '416anew96d89e645yhs'
        headers = self.sec_wx_headers()
        headers.update({'appid': appid, 'user': user, 'ts': stamp,
                        'sign': hashlib.md5(f'{appid}&{secret}&{user}&{stamp}'.encode()).hexdigest()[:16]})
        result = self.session.post('https://uca.wo116114.com/sjgj/openapi/v1/jifenTask/getRequestId',
            json={'openId': self.sec_xcx_openid, 'token': self.sec_wx_token}, headers=headers, timeout=15).json()
        if result.get('code') == 0:
            self.sec_jf_request_id = (result.get('data') or {}).get('requestId', '')
        return bool(self.sec_jf_request_id)

    def sec_wx_login(self):
        self.sec_wx_token = ''
        self.sec_xcx_openid = ''
        self.sec_jf_request_id = ''
        if os.getenv('USE_WX_HOST', '0').lower() not in ('1', 'true', 'yes', 'y', 'on'):
            return False
        host = os.getenv('WX_HOST', '192.168.100.1:8001').strip().rstrip('/')
        if not host.startswith(('http://', 'https://')):
            host = 'http://' + host
        try:
            # The bridge is local; do not send it through the mobile-service proxy.
            with requests.Session() as bridge:
                bridge.trust_env = False
                if UserService._wx_openid_map is None:
                    mapping = {}
                    accounts = bridge.get(host+'/accounts', timeout=10).json()
                    if accounts.get('code') != 0:
                        self.log('联通助理: 微信桥接账号列表不可用')
                        return False
                    for account in accounts.get('data') or []:
                        if account.get('status') != 'alive' or not account.get('openid'):
                            continue
                        result = bridge.post(host+'/wxapp/getPhoneNumber',
                            json={'ref': account['openid'], 'app_id': 'wx1e83eef922822ee0'}, timeout=15).json()
                        raw = ((result.get('data') or {}).get('result') or {}).get('data')
                        if result.get('code') == 0 and raw:
                            phone = (json.loads(raw) if isinstance(raw, str) else raw).get('mobile')
                            if phone:
                                mapping[phone] = account['openid']
                    UserService._wx_openid_map = mapping
                openid = UserService._wx_openid_map.get(self.account_mobile or self.mobile)
                if not openid:
                    self.log('联通助理: 当前手机号未匹配微信桥接账号')
                    return False
                result = bridge.post(host+'/wxapp/getCode',
                    json={'ref': openid, 'app_id': 'wx1e83eef922822ee0'}, timeout=15).json()
                code = ((result.get('data') or {}).get('result') or {}).get('code')
                if result.get('code') != 0 or not code:
                    return False
            result = self.session.post('https://ims.wo116114.com/api/Wx/xcxLogin',
                json={'code': code, 'userid': '', 'account': ''}, headers=self.sec_wx_headers(), timeout=15).json()
            if result.get('code') != 0:
                self.log('联通助理: 微信小程序登录失败，继续使用联通票据')
                return False
            self.sec_wx_token = (result.get('msg') or {}).get('token', '')
            self.sec_xcx_openid = (result.get('data') or {}).get('xcx_openid', '')
            self.sec_get_jf_request_id()
            self.log('联通助理: 微信登录完成，已获取积分请求标识' if self.sec_jf_request_id else '联通助理: 微信已登录，积分请求标识获取失败')
            return bool(self.sec_wx_token)
        except Exception as e:
            self.log(f'联通助理: 微信桥接异常 {type(e).__name__}，继续使用联通票据')
            return False

    def sec_h5_jump(self, task_name):
        if not getattr(self, 'sec_jf_request_id', ''):
            return
        targets = {'添加黑名单': 'blackNameList', '号码标记': 'search', '查看周报': 'weekly',
                   '设置号段拦截': 'numSegment'}
        for name, target in targets.items():
            if name in task_name:
                self.session.get('https://uca.wo116114.com/sjgj/uasp/distribute',
                    params={'to': target, 'se': 'wxMini', 'clientType': 'wxMini',
                            'wxmpToken': self.sec_wx_token, 'jfRequestId': self.sec_jf_request_id},
                    headers=self.sec_wx_headers(), allow_redirects=False, timeout=10)
                return

    def sec_treasure_request(self, path, task_id=None):
        payload = {'activityId': '7'}
        if task_id is not None:
            payload['taskId'] = task_id
        headers = self.sec_wx_headers()
        headers.update({'Content-Type': 'application/x-www-form-urlencoded', 'satoken': self.sec_wx_token,
                        'Origin': 'https://vvm.wo116114.com', 'Referer': 'https://vvm.wo116114.com/activitys/'})
        return self.session.post('https://vvm.wo116114.com/activitys/api/h5/activity/quarter/'+path,
                                  data=payload, headers=headers, timeout=15).json()

    def sec_treasure_task(self):
        if not getattr(self, 'sec_wx_token', ''):
            return
        try:
            result = self.session.post('https://ims.wo116114.com/api/activity/autoDrawPrize',
                json={'activityId': 'uooooo'}, headers=self.sec_wx_headers(), timeout=15).json()
            if result.get('code') == 0:
                self.log('联通助理: 自动抽奖 ' + str((result.get('data') or {}).get('prizeName') or '未中奖'))
            before = self.sec_treasure_request('getPointsHistory')
            if before.get('code') != 0:
                self.log('联通助理宝箱: ' + response_summary(before))
                return
            for _ in range(10):
                shared = self.sec_treasure_request('shareToOther')
                if shared.get('code') != 0:
                    break
                time.sleep(0.8)
            result = self.sec_treasure_request('getPointsHistory')
            score = ((result.get('data') or {}).get('quarterUserInfo') or {}).get('currentScore')
            if result.get('code') == 0 and score is not None:
                self.log(f'联通助理宝箱: 当前积分 {score}', notify=True)
            if os.getenv('draw_lottery'):
                for _ in range(2):
                    result = self.sec_treasure_request('quarterDrawPrize')
                    if result.get('code') != 0:
                        break
                    self.log('联通助理宝箱: ' + str((result.get('data') or {}).get('prizeName') or '未中奖'), notify=True)
                    time.sleep(1)
        except Exception as e:
            self.log(f'联通助理宝箱异常: {type(e).__name__}')

    def markPhoneNumber_sec(self):
        if not getattr(self, 'sec_wx_token', '') or not self.sec_get_jf_request_id():
            self.log('联通助理: 号码标记需要微信桥接登录，跳过')
            return False
        result = self.session.post('https://ims.wo116114.com/api/markPhoneshild/saveMarkPhone',
            json={'userId': '', 'markedNumber': '13088330789', 'flag': 999, 'callType': 2,
                  'jfRequestId': self.sec_jf_request_id, 'markSourceInfo': '联通助理微信'},
            headers=self.sec_wx_headers(), timeout=15).json()
        return result.get('code') == 0

    def syncAddressBook_sec(self):
        url = "https://uca.wo116114.com/sjgj/unicomAssistant/uasp/configs/v1/addressBookBatchConfig?product_line=uasp&entry_point=h5&entry_point_id=edop_unicom_3a6cc75a"
        self.sec_uca_post(url, {
            "opType": "1", "productId": "91311616",
            "addressBookDTOList": [{"addressBookName": "可乐", "addressBookPhoneNo": "13105750575"}]
        })

    def setInterceptionRules_sec(self):
        url = "https://uca.wo116114.com/sjgj/woAssistant/umm/configs/v1/config?product_line=uasp&entry_point=h5&entry_point_id=wxdefbc1986dc757a6"
        self.sec_uca_post(url, {
            "productId": "91311616", "type": 3, "operationType": 0,
            "contents": [{"icon": "alerting", "content": "1", "contentName": "响一声", "contentTag": "8", "name": "rings-once"}]
        })
        time.sleep(2)
        self.sec_uca_post(url, {
            "productId": "91311616", "type": 3, "operationType": 0,
            "contents": [{"icon": "alerting", "content": "0", "contentName": "响一声", "contentTag": "8", "name": "rings-once"}]
        })

    def viewWeeklyReport_sec(self):
        base = "https://uca.wo116114.com/sjgj/unicomAssistant/uasp"
        body = {"productId": "91311616"}
        self.sec_uca_post(f"{base}/configs/v1/weeklySwitchStatus?product_line=uasp&entry_point=h5&entry_point_id=wxdefbc1986dc757a6", body)
        self.sec_uca_post(f"{base}/report/v1/queryKeyData?product_line=uasp&entry_point=h5&entry_point_id=wxdefbc1986dc757a6", body)
        self.sec_uca_post(f"{base}/report/v1/weeklySummary?product_line=uasp&entry_point=h5&entry_point_id=wxdefbc1986dc757a6", body)

    def zhushou_sec(self):
        try:
            headers = {
                "auth-sa-token": self.sec_token, "token": self.sec_token,
                "Content-Type": "application/json", "Accept": "*",
                "User-Agent": "ChinaUnicom4.x/12.3.1 (com.chinaunicom.mobilebusiness; build:77; iOS 16.6.0) Alamofire/4.7.3 unicom{version:iphone_c@12.0301}"
            }
            if getattr(self, 'sec_wx_token', ''):
                headers.update(self.sec_wx_headers())
            self.session.post("https://ims.wo116114.com/api/AiAssistant/autoReply",
                              json={"history": [], "message": "1", "promptId": 10000}, headers=headers, timeout=10)
        except Exception as e:
            self.log(f"安全管家: 智能助手异常: {e}")

    def daijie_sec(self):
        try:
            headers = {
                "auth-sa-token": self.sec_token, "token": self.sec_token, "Authorization": self.sec_token,
                "Content-Type": "application/json",
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/132.0.0.0 Safari/537.36 MicroMessenger/7.0.20.1781(0x6700143B)"
            }
            if getattr(self, 'sec_wx_token', ''):
                headers.update(self.sec_wx_headers())
            self.session.post("https://ims.wo116114.com/api/Assistant/assis_save", json={
                "page_type": 1, "old_ainumber": "XF0", "level": 3, "dialog": "0",
                "opertype": 1, "videoimage": "", "speechtype": "06", "ainumber": "BD1"
            }, headers=headers, timeout=10)
        except Exception as e:
            self.log(f"安全管家: 代接助理异常: {e}")

    def anquanfen_sec(self):
        url = "https://uca.wo116114.com/sjgj/woAssistant/umm/configs/v1/config?product_line=uasp&entry_point=h5&entry_point_id=wxdefbc1986dc757a6"
        score_url = "https://uca.wo116114.com/sjgj/unicomAssistant/uasp/report/v1/queryScore?product_line=uasp&entry_point=h5&entry_point_id=wxdefbc1986dc757a6"
        off_body = {"productId": "91351080", "type": 3, "operationType": 0,
                    "contents": [{"icon": "phone-fraud", "content": "1", "contentName": "疑似诈骗", "contentTag": "0", "name": "fraud"}]}
        on_body = {"productId": "91351080", "type": 3, "operationType": 0,
                   "contents": [{"contentTag": "0", "content": "0"}]}
        self.sec_uca_post(url, off_body, client_type='wxMini')
        time.sleep(2)
        self.sec_uca_post(score_url, {"productId": "91311616"}, client_type='wxMini')
        time.sleep(2)
        self.sec_uca_post(url, on_body, client_type='wxMini')
        time.sleep(2)
        self.sec_uca_post(score_url, {"productId": "91311616"}, client_type='wxMini')
        time.sleep(2)
        self.sec_uca_post(url, off_body, client_type='wxMini')

    def haoduan_sec(self):
        url = "https://uca.wo116114.com/sjgj/woAssistant/umm/configs/v1/config?product_line=uasp&entry_point=h5&entry_point_id=wxdefbc1986dc757a6"
        item_off = {"checked": True, "content": "1", "contentName": "拦截400开头的10位特服号码", "contentTag": "1"}
        item_on = {"checked": False, "content": "0", "contentName": "拦截400开头的10位特服号码", "contentTag": "1"}
        base = {"productId": "91351080", "type": 7, "operationType": 0}
        self.sec_uca_post(url, {**base, "contents": [item_off]}, client_type='wxMini')
        time.sleep(2)
        self.sec_uca_post(url, {**base, "contents": [item_on]}, client_type='wxMini')
        time.sleep(2)
        self.sec_uca_post(url, {**base, "contents": [item_off]}, client_type='wxMini')

    def ojbk_sec(self, taskCode):
        try:
            url = "https://m.jf.10010.com/jf-external-application/jftask/taskFinish"
            headers = self._sec_jf_headers()
            self.session.post(url, json={"taskCode": taskCode}, headers=headers, timeout=10)
        except Exception as e:
            self.log(f"安全管家: 活动浏览异常: {e}")

    def sec_wo_ai_headers(self, use_mobile=False, override_token=None):
        ua_pc = (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/132.0.0.0 Safari/537.36 "
            "MicroMessenger/7.0.20.1781(0x6700143B) NetType/WIFI "
            "MiniProgramEnv/Windows WindowsWechat/WMPF WindowsWechat(0x63090a13) "
            "UnifiedPCWindowsWechat(0xf2541818) XWEB/19201 miniProgram/wx1e83eef922822ee0"
        )
        ua_mobile = (
            "Mozilla/5.0 (iPhone; CPU iPhone OS 16_3 like Mac OS X) "
            "AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/15E148 "
            "MicroMessenger/8.0.69(0x1800452f) NetType/WIFI Language/zh_CN "
            "miniProgram/wx1e83eef922822ee0"
        )
        return {
            "Accept-Language": "zh-CN,zh;q=0.9",
            "Sec-Fetch-Dest": "empty",
            "Sec-Fetch-Mode": "cors",
            "Sec-Fetch-Site": "same-origin",
            "Origin": "https://ai.wo.cn",
            "Authorization": override_token or getattr(self, 'sec_wx_token', '') or self.sec_token,
            "Content-Type": "application/json",
            "Accept": "application/json, text/plain, */*",
            "User-Agent": ua_mobile if use_mobile else ua_pc,
        }

    def sec_get_knowledge_id(self):
        try:
            response = self.session.post(
                "https://ai.wo.cn/web-tongtong/knowledge/getKnowledgeList",
                headers=self.sec_wo_ai_headers(),
                data=json.dumps({"appType": 1}),
                timeout=10,
            )
            res = response.json()
            if res.get("code") == 0 and res.get("data"):
                return res["data"][0].get("id")
            self.log(f"获取知识库ID失败：{res.get('msg') or res}")
        except Exception as e:
            self.log(f"获取知识库ID异常：{e}")
        return ""

    def upload_knowledge_file_sec(self):
        try:
            kid = self.sec_get_knowledge_id()
            if not kid:
                return False
            upload_headers = {
                k: v for k, v in self.sec_wo_ai_headers().items()
                if k.lower() != "content-type"
            }
            files = {"file": ("task_upload.txt", b" ", "text/plain")}
            data = {
                "knowledgeId": kid,
                "fileName": "task_upload.txt",
                "fileType": "text/plain",
                "fileSize": "1",
                "currentPartSize": "1",
                "currentIndex": "1",
                "totalPart": "1",
                "spaceType": "0",
            }
            response = self.session.post(
                "https://ai.wo.cn/web-tongtong/knowledge/uploadLocalFileToKnowledge",
                headers=upload_headers,
                files=files,
                data=data,
                timeout=15,
            )
            res = response.json()
            if res.get("code") == 0:
                self.log("上传知识库文件成功")
                return True
            self.log(f"上传知识库文件失败：{res.get('msg') or res}")
            return False
        except Exception as e:
            self.log(f"安全管家: 上传知识库文件异常: {e}")
            return False

    def sec_get_chat_list(self):
        try:
            headers = self.sec_wo_ai_headers()
            headers["Referer"] = "https://ai.wo.cn/wxMini"
            response = self.session.get(
                "https://ai.wo.cn/web-tongtong/historyChat/list",
                headers=headers,
                timeout=10,
            )
            res = response.json()
            if res.get("code") == 0:
                return ((res.get("data") or {}).get("content") or [])
            if res.get("msg"):
                self.log(f"获取AI对话历史失败：{res.get('msg')}")
        except Exception as e:
            self.log(f"获取AI对话历史异常：{e}")
        return []

    def sec_send_ai_chat(self):
        try:
            session_id = f"mmru{''.join(str(random.randint(0, 9)) for _ in range(10))}"
            request_id = f"rqid_mmru{''.join(str(random.randint(0, 9)) for _ in range(10))}"
            headers = self.sec_wo_ai_headers(use_mobile=True)
            headers["Accept"] = "text/event-stream"
            headers["Referer"] = "https://ai.wo.cn/wxMini/psychologicalApp/chat?id=1&type=ruole"
            payload = {
                "modelKey": "87e622d9e488",
                "message": "帮我推荐1个必吃饭店",
                "deepThink": False,
                "webSearch": False,
                "attachments": [],
                "imgSize": 0,
                "sessionId": session_id,
                "requestId": request_id,
                "promptKey": "",
                "knowledgeId": "",
                "ragSearch": False,
                "moduleType": 12,
            }
            response = self.session.post(
                "https://ai.wo.cn/web-tongtong/chat/chatReplyV2",
                headers=headers,
                data=json.dumps(payload),
                timeout=60,
                stream=True,
            )
            for _ in response.iter_lines():
                pass
            if response.ok:
                self.log("已发送AI对话")
                return True
            self.log(f"发送AI对话失败：HTTP {response.status_code}")
        except Exception as e:
            self.log(f"发送AI对话异常：{e}")
        return False

    def sec_get_share_key(self, session_id):
        try:
            headers = self.sec_wo_ai_headers()
            headers["Referer"] = "https://ai.wo.cn/wxMini"
            response = self.session.post(
                "https://ai.wo.cn/web-tongtong/historyChat/shareDetail",
                headers=headers,
                data=json.dumps({"sessionId": session_id}),
                timeout=10,
            )
            res = response.json()
            if res.get("code") == 0 and res.get("data"):
                return str(res["data"])
            self.log(f"获取分享key失败：{res.get('msg') or res}")
        except Exception as e:
            self.log(f"获取分享key异常：{e}")
        return ""

    def sec_view_share_detail(self, key, view_token):
        try:
            response = self.session.post(
                "https://ai.wo.cn/web-tongtong/historyChat/getShareDetail",
                headers=self.sec_wo_ai_headers(use_mobile=True, override_token=view_token),
                data=json.dumps({"key": key, "pageSize": 10, "pageNum": 1}),
                timeout=10,
            )
            res = response.json()
            if res.get("code") == 0:
                self.log("查看分享对话成功")
                return True
            self.log(f"查看分享对话失败：{res.get('msg') or res}")
        except Exception as e:
            self.log(f"查看分享对话异常：{e}")
        return False

    def share_ai_chat_sec(self, taskCode=""):
        try:
            content = self.sec_get_chat_list()
            if not content:
                self.log("暂无AI对话历史，先发送一条对话...")
                if not self.sec_send_ai_chat():
                    return False
                time.sleep(2)
                content = self.sec_get_chat_list()
            if not content:
                self.log("仍无AI对话历史，跳过分享任务")
                return False
            session_id = content[0].get("chatSessionId", "")
            if not session_id:
                self.log("获取分享key失败：缺少sessionId")
                return False
            share_key = self.sec_get_share_key(session_id)
            if not share_key:
                return False
            self.sec_ai_share_key = share_key
            if taskCode:
                self.sec_share_task_code = taskCode
            short_key = share_key[:8] + "..." if len(share_key) > 8 else share_key
            self.log(f"AI对话分享key获取成功: {short_key}")
            return True
        except Exception as e:
            self.log(f"安全管家: 分享AI对话异常: {e}")
            return False

    def role_chat_sec(self):
        try:
            session_id = f"mmrp{''.join(str(random.randint(0, 9)) for _ in range(10))}"
            request_id = f"rqid_mmrp{''.join(str(random.randint(0, 9)) for _ in range(10))}"
            headers = self.sec_wo_ai_headers()
            headers["Accept"] = "text/event-stream"
            headers["Referer"] = "https://ai.wo.cn/wxMini/psychologicalApp/chat?id=1&type=ruole"
            response = self.session.post(
                "https://ai.wo.cn/web-tongtong/lxzn/chat",
                headers=headers,
                data=json.dumps({
                    "sessionId": session_id,
                    "requestId": request_id,
                    "roleId": 1,
                    "message": "我有拖延症，好多事情不想做。",
                }),
                timeout=60,
                stream=True,
            )
            for _ in response.iter_lines():
                pass
            if not response.ok:
                self.log(f"角色助手对话失败：HTTP {response.status_code}")
                return False
            self.log("角色助手对话完成")
            return True
        except Exception as e:
            self.log(f"安全管家: 角色助手对话异常: {e}")
            return False

    def sec_finalize_share_ai_task(self):
        if not self.sec_share_task_code:
            return False
        self.sec_track_pending_claim(self.sec_share_task_code, self.sec_share_task_name)
        latest_task = self.sec_refresh_task_snapshot(
            self.sec_share_task_code,
            self.sec_share_task_name,
            retries=5,
            delay=2,
        )
        if not latest_task:
            self.sec_refresh_security_context(refresh_secret=True)
            latest_task = self.sec_refresh_task_snapshot(
                self.sec_share_task_code,
                self.sec_share_task_name,
                retries=5,
                delay=2,
            )
        if not latest_task:
            self.log("联通助理-分享AI助手对话：互看后未查询到任务状态")
            return False
        finish_count, need_count, finish_text = self.sec_parse_task(latest_task)
        if finish_text == "待领取" or (need_count > 0 and finish_count >= need_count):
            self.log("联通助理-分享AI助手对话：互看完成，尝试领取奖励")
            receive_state = self.receivePoints_sec(self.sec_share_task_code, self.sec_share_task_name)
            if receive_state in ("received", "auto"):
                self.getUserInfo_sec()
                return True
            if receive_state == "pending":
                self.sec_recover_pending_claims(rounds=2, delay=6, refresh_context=True)
                if self.sec_share_task_code not in self.sec_pending_claim_tasks:
                    return True
        self.log(f"联通助理-分享AI助手对话：互看后状态 {finish_count}/{need_count} - {finish_text}")
        return False

    def _sec_jf_headers(self, with_signature=False):
        headers = {
            "ticket": unquote(self.sec_ticket),
            "User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 16_6 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/15E148 unicom{version:iphone_c@12.0301};ltst;OSVersion/16.6",
            "partnersid": "1702",
            "clienttype": "wxMini",
            "pageid": "s768585605959178240",
            "Content-Type": "application/json",
            "Accept": "application/json, text/plain, */*",
            "Origin": "https://m.jf.10010.com",
            "sec-fetch-dest": "empty",
            "sec-fetch-mode": "cors",
            "sec-fetch-site": "same-origin",
        }
        if hasattr(self, 'sec_jeaId') and self.sec_jeaId:
            headers["Cookie"] = f"_jea_id={self.sec_jeaId};"
        if getattr(self, 'sec_jf_request_id', ''):
            headers['jfRequestId'] = self.sec_jf_request_id
        if with_signature:
            headers.update(self.build_signature_headers_sec())
        return headers

    def update_sec_jea_id(self, response=None):
        jea_id = ""
        if response is not None:
            cookie = response.headers.get("Set-Cookie", "")
            match = re.search(r"_jea_id=([^;]+)", cookie)
            if match:
                jea_id = match.group(1)
        if not jea_id:
            for cookie_item in self.session.cookies:
                if cookie_item.name == "_jea_id":
                    jea_id = cookie_item.value
                    break
        if jea_id:
            self.sec_jeaId = jea_id
        return jea_id

    def sec_query_task_list(self):
        url = "https://m.jf.10010.com/jf-external-application/jftask/taskDetail"
        last_error = ""
        for attempt in range(1, 4):
            response = None
            try:
                response = self.session.post(url, json={}, headers=self._sec_jf_headers(), timeout=15)
                self.update_sec_jea_id(response)
                res = response.json()
                task_detail = ((res or {}).get("data") or {}).get("taskDetail") or {}
                return task_detail.get("taskList", [])
            except ValueError:
                preview = ((response.text if response is not None else "") or "").strip().replace("\n", " ")
                last_error = f"非JSON响应[{attempt}/3]: {preview[:60] or 'empty'}"
            except Exception as e:
                last_error = str(e)
            if attempt < 3:
                time.sleep(2)
        self.log(f"联通助理任务列表查询异常: {last_error}")
        return []

    def sec_parse_task(self, task):
        finish_count = safe_int(task.get("finishCount", 0))
        need_count = safe_int(task.get("needCount", 0))
        finish_text = task.get("finishText") or task.get("taskStatusName") or task.get("taskStatusDesc") or "未知状态"
        return finish_count, need_count, finish_text

    def sec_supports_delayed_claim(self, task_name):
        delayed_keywords = (
            "上传知识库文件",
            "分享AI助手对话",
            "角色助手对话",
        )
        return any(keyword in task_name for keyword in delayed_keywords)

    def sec_track_pending_claim(self, task_code, task_name):
        if task_code and task_name and self.sec_supports_delayed_claim(task_name):
            self.sec_pending_claim_tasks[task_code] = task_name

    def sec_untrack_pending_claim(self, task_code):
        if task_code:
            self.sec_pending_claim_tasks.pop(task_code, None)

    def sec_refresh_security_context(self, refresh_secret=False):
        try:
            self.sec_ticket1 = ""
            self.sec_token = ""
            self.sec_ticket = ""
            if not getattr(self, 'sec_wx_token', ''):
                self.getTicketByNative_sec()
                if not getattr(self, 'sec_ticket1', None):
                    return False
                self.getAuthToken_sec()
                if not getattr(self, 'sec_token', None):
                    return False
            self.getTicketForJF_sec()
            if not getattr(self, 'sec_ticket', None):
                return False
            if refresh_secret:
                self.sec_secretKey = None
                if not self.get_secret_key_sec(silent=True):
                    return False
            return True
        except Exception as e:
            self.log(f"联通助理上下文刷新异常: {e}")
            return False

    def sec_get_task_snapshot(self, task_code="", task_name=""):
        for task in self.sec_query_task_list():
            if task_code and task.get("taskCode") == task_code:
                return task
            if task_name and task.get("taskName") == task_name:
                return task
        return None

    def sec_refresh_task_snapshot(self, task_code, task_name, retries=3, delay=2):
        latest_task = None
        for attempt in range(retries):
            if attempt:
                time.sleep(delay)
            latest_task = self.sec_get_task_snapshot(task_code, task_name)
            if not latest_task:
                continue
            finish_count, need_count, finish_text = self.sec_parse_task(latest_task)
            if finish_text == "待领取" or (need_count > 0 and finish_count >= need_count):
                return latest_task
        return latest_task

    def sec_should_manual_finish(self, task_name):
        manual_keywords = (
            "新增亲情守护成员",
            "新增宽带绑定",
            "语音提醒",
            "反诈险领取",
            "设置日程提醒",
        )
        return any(keyword in task_name for keyword in manual_keywords)

    def sec_wait_seconds(self, task_name):
        if any(keyword in task_name for keyword in ("上传知识库文件", "分享AI助手对话", "角色助手对话")):
            return 5
        if any(keyword in task_name for keyword in ("添加黑名单", "骚扰拦截设置", "安全分提升", "号段拦截")):
            return 8
        return 4

    def receivePoints_sec(self, taskCode, taskName=""):
        url = "https://m.jf.10010.com/jf-external-application/jftask/receive"
        last_error = ""
        for attempt in range(1, 3):
            response = None
            try:
                headers = self._sec_jf_headers(with_signature=True)
                response = self.session.post(url, json={"taskCode": taskCode}, headers=headers, timeout=10)
                self.update_sec_jea_id(response)
                res = response.json()
                score = str((res.get("data") or {}).get("score") or "").strip()
                msg = str(res.get("msg") or "").strip()
                if score:
                    self.sec_untrack_pending_claim(taskCode)
                    self.log(f"安全管家: 领取{score}成功", notify=True)
                    return "received"
                if "任务未完成" in msg or "不可领取" in msg:
                    self.log("领取任务未完成")
                    return "pending"
                if "自动发放" in msg or "已领取" in msg:
                    self.sec_untrack_pending_claim(taskCode)
                    self.log("任务已完成且奖励已领取")
                    return "auto"
                if msg:
                    self.log(f"领取失败：{msg}")
                    return "failed"
                self.log(f"领取失败：{res}")
                return "failed"
            except ValueError:
                preview = ((response.text if response is not None else "") or "").strip().replace("\n", " ")
                last_error = f"非JSON响应[{attempt}/2]: {preview[:60] or 'empty'}"
            except Exception as e:
                last_error = str(e)
            if attempt < 2:
                time.sleep(2)
        self.log(f"安全管家: 领取积分异常: {last_error}")
        return "error"

    def finishTask_sec(self, taskCode, taskName):
        try:
            url = "https://m.jf.10010.com/jf-external-application/jftask/toFinish"
            headers = self._sec_jf_headers(with_signature=True)
            response = self.session.post(url, json={"taskCode": taskCode}, headers=headers, timeout=10)
            self.update_sec_jea_id(response)
            self.sec_h5_jump(taskName)
            action_map = {
                "添加黑名单": self.addToBlacklist_sec,
                "号码标记": self.markPhoneNumber_sec,
                "同步通讯录": self.syncAddressBook_sec,
                "骚扰拦截设置": self.setInterceptionRules_sec,
                "智能助手": self.zhushou_sec,
                "代接助理": self.daijie_sec,
                "安全分": self.anquanfen_sec,
                "号段拦截": self.haoduan_sec,
                "查看周报": self.viewWeeklyReport_sec,
                "活动浏览": lambda: self.ojbk_sec(taskCode),
                "上传知识库文件": self.upload_knowledge_file_sec,
                "分享AI助手对话": lambda: self.share_ai_chat_sec(taskCode),
                "角色助手对话": self.role_chat_sec,
            }
            for key, action in action_map.items():
                if key in taskName:
                    result = action()
                    return False if result is False else True
            self.log(f"任务 {taskName} 需要手动完成")
            return False
        except Exception as e:
            self.log(f"安全管家: finishTask异常: {e}")
            return False

    def signIn_sec(self, taskCode):
        try:
            url = "https://m.jf.10010.com/jf-external-application/jftask/sign"
            headers = self._sec_jf_headers(with_signature=True)
            response = self.session.post(url, json={"taskCode": taskCode}, headers=headers, timeout=10)
            self.update_sec_jea_id(response)
            res = response.json()
            if res.get("code") == "0000":
                return True
            self.log(f"签到失败：{res.get('msg') if res else '状态未知'}")
            return False
        except Exception as e:
            self.log(f"安全管家: 签到异常: {e}")
            return False

    def executeAllTasks_sec(self):
        try:
            task_list = self.sec_query_task_list()
            if not task_list:
                self.log("联通助理任务列表查询失败")
                return
            for task in task_list:
                task_name = task.get("taskName", "")
                task_code = task.get("taskCode", "")
                if '签到' not in task_name:
                    continue
                finish_count, need_count, finish_text = self.sec_parse_task(task)
                self.log(f"{task_name}：{finish_count}/{need_count} - {finish_text}")
                if not task_code or need_count <= 0:
                    self.log("---------------------")
                    continue
                if finish_count >= need_count:
                    if finish_text == "待领取":
                        time.sleep(2)
                        receive_state = self.receivePoints_sec(task_code, task_name)
                        if receive_state == "pending":
                            self.sec_track_pending_claim(task_code, task_name)
                    else:
                        self.log("任务已完成且奖励已领取")
                    self.log("---------------------")
                    continue
                remaining = max(need_count - finish_count, 1)
                self.log(f"任务未完成，需要再执行 {remaining} 次")
                if self.sec_should_manual_finish(task_name):
                    self.log(f"任务 {task_name} 需要手动完成")
                    self.log("---------------------")
                    continue
                for i in range(remaining):
                    try:
                        if i:
                            time.sleep(2)
                        handled = self.signIn_sec(task_code) if "签到" in task_name else self.finishTask_sec(task_code, task_name)
                        if not handled:
                            break
                        wait_seconds = self.sec_wait_seconds(task_name)
                        if wait_seconds > 0:
                            time.sleep(wait_seconds)
                        latest_task = self.sec_refresh_task_snapshot(task_code, task_name, retries=3, delay=2)
                        if latest_task:
                            finish_count, need_count, finish_text = self.sec_parse_task(latest_task)
                        if not latest_task or (finish_text != "待领取" and finish_count < need_count):
                            self.log(f"{task_name}：已提交操作，服务端进度仍为 {finish_count}/{need_count}")
                            self.sec_track_pending_claim(task_code, task_name)
                            break
                        self.log(f"第 {i + 1} 次执行{task_name}已确认完成")
                        receive_state = self.receivePoints_sec(task_code, task_name)
                        if receive_state == "pending":
                            self.sec_track_pending_claim(task_code, task_name)
                        if receive_state in ("received", "auto"):
                            break
                        if need_count > 0 and finish_count >= need_count:
                            self.log("任务已完成且奖励已领取")
                            break
                    except Exception as e:
                        self.log(f"执行 {task_name} 失败：{e}")
                        break
                self.log("---------------------")
        except Exception as e:
            self.log(f"联通助理任务执行异常: {e}")

    def getUserInfo_sec(self):
        url = "https://m.jf.10010.com/jf-external-application/jftask/userInfo"
        last_error = ""
        for attempt in range(1, 3):
            response = None
            try:
                headers = self._sec_jf_headers()
                response = self.session.post(url, json={}, headers=headers, timeout=10)
                self.update_sec_jea_id(response)
                res = response.json()
                if not res or res.get('code') != '0000' or not res.get('data'):
                    self.log(f"安全管家: 查询积分失败: {res.get('msg') if res else '无响应'}")
                    return
                current = int(res['data'].get('availableScore', 0))
                today = res['data'].get('todayEarnScore', 0)
                if not hasattr(self, 'sec_oldJFPoints') or self.sec_oldJFPoints is None:
                    self.sec_oldJFPoints = current
                    self.log(f"当前积分：{current}，今日已赚 {today}")
                else:
                    gained = current - self.sec_oldJFPoints
                    user_label = mask_str(self.mobile) if self.mobile else f"账号[{self.index}]"
                    self.log(f"安全管家: 用户{user_label}积分变动：{self.sec_oldJFPoints} → {current} | 新增: {gained}", notify=True)
                return
            except ValueError:
                preview = ((response.text if response is not None else "") or "").strip().replace("\n", " ")
                last_error = f"非JSON响应[{attempt}/2]: {preview[:60] or 'empty'}"
            except Exception as e:
                last_error = str(e)
            if attempt < 2:
                time.sleep(2)
        self.log(f"安全管家: 查询积分异常: {last_error}")

    def sec_recover_pending_claims(self, rounds=2, delay=12, refresh_context=False):
        if not self.sec_pending_claim_tasks:
            return False
        recovered = False
        last_status_map = {}
        self.log(f"联通助理：待补领任务 {len(self.sec_pending_claim_tasks)} 个，开始补查")
        for attempt in range(rounds):
            if attempt:
                time.sleep(delay)
            if not self.sec_pending_claim_tasks:
                break
            if refresh_context and not self.sec_refresh_security_context(refresh_secret=True):
                continue
            for task_code, task_name in list(self.sec_pending_claim_tasks.items()):
                latest_task = self.sec_refresh_task_snapshot(task_code, task_name, retries=3, delay=2)
                if not latest_task:
                    status_key = "missing"
                    if last_status_map.get(task_code) != status_key:
                        self.log(f"{task_name}：补查未取到任务状态")
                        last_status_map[task_code] = status_key
                    continue
                finish_count, need_count, finish_text = self.sec_parse_task(latest_task)
                if finish_text == "待领取" or (need_count > 0 and finish_count >= need_count):
                    self.log(f"{task_name}：补查后尝试领取")
                    receive_state = self.receivePoints_sec(task_code, task_name)
                    if receive_state in ("received", "auto"):
                        recovered = True
                        last_status_map.pop(task_code, None)
                        continue
                else:
                    status_key = f"{finish_count}/{need_count}-{finish_text}"
                    if last_status_map.get(task_code) != status_key:
                        self.log(f"{task_name}：补查状态 {finish_count}/{need_count} - {finish_text}")
                        last_status_map[task_code] = status_key
        if recovered:
            self.getUserInfo_sec()
        if self.sec_pending_claim_tasks:
            names = "、".join(self.sec_pending_claim_tasks.values())
            self.log(f"联通助理：仍待补领 {names}")
        return recovered

    def securityButlerTask(self, is_query_only=False):
        self.log("==== 联通安全管家 ====")
        if not self.ecs_token:
            self.log("安全管家: 缺少 ecs_token，跳过")
            return
        try:
            self.sec_wx_login()
            if not getattr(self, 'sec_wx_token', ''):
                self.getTicketByNative_sec()
                if not getattr(self, 'sec_ticket1', None): return
                self.getAuthToken_sec()
                if not getattr(self, 'sec_token', None): return
            self.getTicketForJF_sec()
            if not getattr(self, 'sec_ticket', None): return
            self.sec_oldJFPoints = None
            self.getUserInfo_sec()
            if is_query_only:
                self.log("联通助理积分：[查询模式] 跳过任务执行")
                return
            self.sec_treasure_task()
            self.get_secret_key_sec()
            self.executeAllTasks_sec()
            self.log("等待积分到账，等待一会...")
            self.sec_recover_pending_claims(rounds=2, delay=12, refresh_context=True)
            time.sleep(3)
            self.getUserInfo_sec()
        except Exception as e:
            self.log(f"安全管家: 异常: {e}")

    def aiting_query_integral(self):
        url = "https://m.jf.10010.com/jf-external-application/jftask/userInfo"
        response = self.session.post(url, json={}, headers=self.aiting_jf_headers())
        res = response.json()
        if res.get('code') == '0000':
            data = res.get('data', {})
            self.log(f"爱听任务: 积分概览 - 今日已赚 {data.get('todayEarnScore')}, 当前余额 {data.get('availableScore')}", notify=True)
            return data
        self.log(f"爱听任务: 积分查询失败 - {response_summary(res)}")
        return None

    def aiting_referer(self):
        return getattr(self, 'aiting_well_url', '') or (
            f"https://m.jf.10010.com/ts-mobile/well/{self.aiting_pageid}"
            f"?partnersId={getattr(self, 'aiting_partners_id', '1564')}&type=02&ticket={self.aiting_biz_ticket}"
        )

    def aiting_jf_headers(self, with_signature=False):
        headers = {
            'ticket': unquote(self.aiting_biz_ticket),
            'pageid': getattr(self, 'aiting_pageid', 's789081246969976832'),
            'clienttype': getattr(self, 'aiting_client_type', 'aiting_ios'),
            'partnersid': getattr(self, 'aiting_partners_id', '1564'),
            'content-type': 'application/json;charset=UTF-8',
            'User-Agent': 'Mozilla/5.0 (iPhone; CPU iPhone OS 16_6 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/15E148 unicom{version:iphone_c@13.0200};ltst;OSVersion/16.6',
            'Origin': 'https://m.jf.10010.com',
            'Host': 'm.jf.10010.com',
        }
        if with_signature:
            signature = self.build_signature_headers_aiting()
            if not signature:
                return None
            headers.update(signature)
            headers['Referer'] = self.aiting_referer()
        return headers

    def get_secret_key_aiting(self):
        if getattr(self, 'aiting_secretKey', None):
            return self.aiting_secretKey
        try:
            res = self.session.get(
                "https://m.jf.10010.com/jf-external-application/jftask/getSecretKey",
                headers=self.aiting_jf_headers(),
                timeout=10,
            )
            data = res.json()
            secret = data.get('data', {}).get('secretKey')
            if data.get('code') == '0000' and secret:
                self.aiting_secretKey = secret.encode('utf-8')
                return self.aiting_secretKey
            self.log(f"爱听任务: getSecretKey 失败 - {response_summary(data)}")
        except Exception as e:
            self.log(f"爱听任务: getSecretKey 异常: {e}")
        return None

    def build_signature_headers_aiting(self):
        secret_key = self.get_secret_key_aiting()
        if not secret_key:
            return {}
        request_ts = str(round(time.time() * 1000))
        nonce = ''.join(random.choices('0123456789abcdefghijklmnopqrstuvwxyz', k=8))
        signature = hmac.new(
            secret_key, f"{nonce}{request_ts}".encode('utf-8'), hashlib.sha256,
        ).hexdigest()
        return {
            'x-request-timestamp': request_ts,
            'x-request-nonce': nonce,
            'x-request-signature': signature,
        }

    def ltzf_task(self):
        if not UserService.wocare_available:
            return
        self.log("==== 联通祝福 ====")
        try:
            self.session.head("https://wocare.unisk.cn", timeout=3)
        except (requests.exceptions.ConnectionError, requests.exceptions.Timeout):
            self.log("联通祝福: 沃关怀请求超时或连接失败，本轮跳过")
            UserService.wocare_available = False
            return
        except Exception:
            pass
        base_url = "https://wocare.unisk.cn/mbh/getToken"
        params = {
            "channelType": WOCARE_CONSTANTS["serviceLife"],
            "homePage": "home",
            "duanlianjieabc": "qAz2m"
        }
        targetUrl = f"{base_url}?{urlencode(params)}"
        res = self.openPlatLineNew(targetUrl)
        if not res or 'ticket' not in res:
            self.log("联通祝福: 获取Ticket失败")
            return
        ticket = res['ticket']
        if not self.wocare_getToken(ticket):
            self.log("联通祝福: 获取Wocare Token失败")
            return
        self.wocare_getSpecificityBanner()
        wocare_activities = [
            {"name": "星座配对", "id": 2},
            {"name": "大转盘", "id": 3},
            {"name": "盲盒抽奖", "id": 4}
        ]
        for activity in wocare_activities:
            self.wocare_getDrawTask(activity)
            self.wocare_loadInit(activity)

    def openPlatLineNew(self, to_url):
        try:
            base_url = "https://m.client.10010.com/mobileService/openPlatform/openPlatLineNew.htm"
            params = {"to_url": to_url}
            for attempt in range(1, 4):
                try:
                    res = self.session.get(base_url, params=params, allow_redirects=False, timeout=15)
                    break
                except Exception as e:
                    err_msg = str(e)
                    if attempt < 3 and os.environ.get("UNICOM_PROXY_API") and ("Max retries exceeded" in err_msg or "timed out" in err_msg.lower() or "connection" in err_msg.lower() or "SOCKS" in err_msg):
                        self.log(f"openPlatLineNew 第{attempt}次异常触发故障转移: {err_msg}")
                        self.failover_proxy()
                        continue
                    self.log(f"openPlatLineNew 第{attempt}次重试 - 异常: {e}")
                    if attempt == 3:
                         return None
                    time.sleep(2)
            if res.status_code == 302 and 'Location' in res.headers:
                loc = res.headers['Location']
                parsed = urlparse(loc)
                qs = parse_qs(parsed.query)
                ticket = qs.get('ticket', [''])[0]
                type_val = qs.get('type', [''])[0]
                if ticket:
                    return {'ticket': ticket, 'type': type_val, 'loc': loc}
                else:
                    self.log("openPlatLineNew: 重定向URL中无ticket")
            else:
                self.log(f"openPlatLineNew: 状态码{res.status_code} (期望302)")
        except Exception as e:
            self.log(f"openPlatLineNew 异常: {str(e)}")
        return None

    def random_string(self, length, chars=string.ascii_letters + string.digits):
        return ''.join(random.choice(chars) for _ in range(length))

    def get_bizchannelinfo(self):
        info = {
            "bizChannelCode": "225",
            "disriBiz": "party",
            "unionSessionId": "",
            "stType": "",
            "stDesmobile": "",
            "source": "",
            "rptId": self.rptId,
            "ticket": "",
            "tongdunTokenId": self.tokenId_cookie,
            "xindunTokenId": self.unicomTokenId
        }
        return json.dumps(info)

    def get_epay_authinfo(self):
        info = {
            "mobile": "",
            "sessionId": getattr(self, 'sessionId', ''),
            "tokenId": getattr(self, 'tokenId', ''),
            "userId": ""
        }
        return json.dumps(info)

    def ttlxj_task(self, is_query_only=False):
        self.log("==== 天天领现金 ====")
        for attempt in range(1, 31):
            try:
                ticket_res = self.openPlatLineNew("https://epay.10010.com/ci-mps-st-web/ttlxj/")
                if not ticket_res or not ticket_res.get('ticket'):
                    if attempt < 30:
                        self.log(f"天天领现金: 获取Ticket失败，正在重试 ({attempt}/30)...")
                        time.sleep(2)
                        continue
                    else:
                        self.log("天天领现金: 获取Ticket失败，已达最大重试次数，跳过任务")
                        return
                ticket = ticket_res['ticket']
                type_val = ticket_res['type']
                if self.ttlxj_authorize(ticket, type_val, ticket_res['loc']):
                    if self.ttlxj_auth_check():
                         if is_query_only:
                            self.ttlxj_query_available()
                            return
                         self.ttlxj_do_tasks()
                         self.ttlxj_query_available()
                         break
                else:
                     if attempt < 30:
                        self.log(f"天天领现金: 授权失败，正在重试 ({attempt}/30)...")
                        time.sleep(2)
                     else:
                        self.log("天天领现金: 授权失败，已达最大重试次数")
            except Exception as e:
                if attempt < 30:
                    self.log(f"天天领现金: 任务异常 ({e})，正在重试 ({attempt}/30)...")
                    time.sleep(2)
                else:
                    self.log(f"天天领现金: 任务异常: {e}")

    def ttlxj_authorize(self, ticket, type_val, referer_url):
        try:
            url = "https://epay.10010.com/woauth2/v2/authorize"
            headers = {
                "Origin": "https://epay.10010.com",
                "Referer": referer_url
            }
            payload = {
                "response_type": "rptid",
                "client_id": "73b138fd-250c-4126-94e2-48cbcc8b9cbe",
                "redirect_uri": "https://epay.10010.com/ci-mps-st-web/",
                "login_hint": {
                    "credential_type": "st_ticket",
                    "credential": ticket,
                    "st_type": type_val,
                    "force_logout": True,
                    "source": "app_sjyyt"
                },
                "device_info": {
                    "token_id": f"chinaunicom-pro-{int(time.time()*1000)}-{self.random_string(13)}",
                    "trace_id": self.random_string(32)
                }
            }
            res = self.session.post(url, json=payload, headers=headers, timeout=10)
            if res.status_code == 200:
                return True
            else:
                self.log(f"天天领现金: Authorize失败[{res.status_code}]: {res.text}")
                return False
        except Exception as e:
             self.log(f"ttlxj_authorize error: {e}")
             return False

    def ttlxj_auth_check(self):
        try:
            url = "https://epay.10010.com/ps-pafs-auth-front/v1/auth/check"
            headers = {
                "bizchannelinfo": self.get_bizchannelinfo()
            }
            res = self.session.post(url, headers=headers, json={}, timeout=10)
            data = res.json()
            code = data.get("code")
            if code == "0000":
                auth_info = data.get("data", {}).get("authInfo", {})
                self.sessionId = auth_info.get("sessionId", "")
                self.tokenId = auth_info.get("tokenId", "")
                self.epay_userId = auth_info.get("userId", "")
                return True
            elif code == "2101000100":
                login_url = data.get("data", {}).get("woauth_login_url")
                if login_url:
                    return self.ttlxj_login(login_url)
            else:
                self.log(f"天天领现金: AuthCheck失败[{code}]: {data.get('msg')}")
                return False
        except Exception as e:
            self.log(f"ttlxj_auth_check error: {e}")
            return False

    def ttlxj_login(self, login_url):
        try:
            full_url = f"{login_url}https://epay.10010.com/ci-mcss-party-web/clockIn/?bizFrom=225&bizChannelCode=225"
            res = self.session.get(full_url, allow_redirects=False, timeout=10)
            if res.status_code == 302 and 'Location' in res.headers:
                loc = res.headers['Location']
                parsed = urlparse(loc)
                qs = parse_qs(parsed.query)
                rptid = qs.get('rptid', [''])[0]
                if rptid:
                    self.rptId = rptid
                    return self.ttlxj_auth_check()
                else:
                    self.log("天天领现金: Login跳转后无rptid")
            else:
                self.log(f"天天领现金: Login失败[{res.status_code}]")
            return False
        except Exception as e:
            self.log(f"ttlxj_login error: {e}")
            return False

    def ttlxj_do_tasks(self):
        info_url = "https://epay.10010.com/ci-mcss-party-front/v1/ttlxj/userDrawInfo"
        headers = {
            "bizchannelinfo": self.get_bizchannelinfo(),
            "authinfo": self.get_epay_authinfo()
        }
        res = self.request("post", info_url, json={}, headers=headers)
        if not res: return
        data = res.json()
        if data.get('code') == '0000':
            day_of_week = data.get("data", {}).get("dayOfWeek", "")
            draw_key = f"day{day_of_week}"
            has_not_clocked_in = data.get("data", {}).get(draw_key) == "1"
            if has_not_clocked_in:
                self.log(f"天天领现金: 今天未打卡", notify=True)
                today_js = (datetime.now().weekday() + 1) % 7
                draw_type = "C" if today_js == 0 else "B"
                self.ttlxj_unifyDrawNew(draw_type)
            else:
                 self.log(f"天天领现金: 今天已打卡", notify=True)
        else:
            self.log(f"天天领现金: 查询失败: {data.get('msg')}")

    def ttlxj_unifyDrawNew(self, draw_type):
        draw_url = "https://epay.10010.com/ci-mcss-party-front/v1/ttlxj/unifyDrawNew"
        headers = {
            "bizchannelinfo": self.get_bizchannelinfo(),
            "authinfo": self.get_epay_authinfo()
        }
        req_data = {
            "drawType": draw_type,
            "bizFrom": "225",
            "activityId": "TTLXJ20210330"
        }
        res = self.request("post", draw_url, data=req_data, headers=headers)
        if not res: return
        data = res.json()
        if data.get('code') == '0000':
            result = data.get('data') or {}
            code = result.get('returnCode')
            if code is not None and str(code) not in ('0', '0000'):
                self.log(f"天天领现金: 抽奖未完成[{code}]: {result.get('returnMsg') or '业务失败'}")
                return
            prize = result.get('prizeName')
            self.log(f"天天领现金: {('抽奖成功: ' + prize) if prize else '请求已处理，未返回奖品'}", notify=True)
        else:
            self.log(f"天天领现金: 抽奖失败: {data.get('msg')}")

    def ttlxj_query_available(self):
        avail_url = "https://epay.10010.com/ci-mcss-party-front/v1/ttlxj/queryAvailable"
        headers = {
            "bizchannelinfo": self.get_bizchannelinfo(),
            "authinfo": self.get_epay_authinfo()
        }
        res = self.request("post", avail_url, json={}, headers=headers)
        if not res: return
        data = res.json()
        if data.get('code') == '0000':
            d = data.get('data', {})
            code = d.get('returnCode')
            if code is not None and str(code) not in ('0', '0000'):
                self.log(f"天天领现金: 查询余额未完成[{code}]: {d.get('returnMsg') or '业务失败'}")
                return
            amount_raw = int(d.get('availableAmount', '0'))
            amount_yuan = f"{amount_raw / 100:.2f}"
            msg = f"天天领现金: 可用立减金: {amount_yuan}元"
            seven_day = int(d.get('sevenDayExpireAmount', 0))
            if seven_day > 0:
                msg += f", 7天内过期立减金: {seven_day / 100:.2f}元"
            min_exp_amt = int(d.get('minExpireAmount', 0))
            min_exp_date = d.get('minExpireDate')
            if min_exp_amt > 0 and min_exp_date:
                msg += f", 最早过期立减金: {min_exp_amt / 100:.2f}元 -- {min_exp_date}过期"
            self.log(msg, notify=True)
        else:
            self.log(f"天天领现金: 查询余额失败: {data.get('msg')}")

    def ttxc_headers(self, auth=True, ecs=False):
        headers = {
            "user-agent": COMMON_CONSTANTS["MARKET_H5_UA"],
            "content-type": "application/json",
            "accept": "*/*",
            "origin": "https://epay.10010.com",
            "referer": TTXC_REFERER,
            "x-requested-with": "com.sinovatech.unicom.ui",
        }
        if auth and getattr(self, "ttxc_token", ""):
            headers["authorization"] = self.ttxc_token
        if ecs and self.ecs_token:
            headers["Cookie"] = f"ecs_token={self.ecs_token}"
        return headers

    def ttxc_post(self, path, payload=None, auth=True, with_user=True, ecs=False):
        data = dict(payload or {})
        if with_user:
            data.setdefault("userId", getattr(self, "ttxc_user_id", ""))
        data.setdefault("channel", TTXC_CHANNEL)
        res = self.request("post", f"{TTXC_BASE_URL}{path}", json=data, headers=self.ttxc_headers(auth=auth, ecs=ecs), timeout=10)
        if not res:
            return {}
        try:
            result = res.json()
            for value in (result, result.get('data')):
                if isinstance(value, dict):
                    level = value.get('chargeLevel')
                    if isinstance(level, dict) and isinstance(level.get('carbonNum'), (int, float)):
                        self.ttxc_carbon = max(0, level['carbonNum'])
            return result
        except Exception:
            return {}

    def ttxc_init_ttgame(self):
        self.session.cookies.set("ecs_token", self.ecs_token)
        url = f"{TTXC_APP_BASE_URL}/v1/login/ttGame?channel={TTXC_CHANNEL}&rptId="
        data = {}
        for attempt in range(1, 4):
            data = self.ttxc_json(self.request("post", url, json={"unicomTokenId": self.unicomTokenId}, headers=self.ttxc_headers(auth=False, ecs=True), timeout=10))
            if data.get("code") == "0000":
                return True
            if data.get("code") == "4003" and data.get("data") and self.ttxc_finish_woauth(data.get("data")):
                data = self.ttxc_json(self.request("post", url, json={"unicomTokenId": self.unicomTokenId}, headers=self.ttxc_headers(auth=False, ecs=True), timeout=10))
                if data.get("code") == "0000":
                    return True
            if attempt < 3:
                time.sleep(2)
        self.log(f"通通乡村: 初始化失败[{data.get('code')}]: {data.get('msg', '')}")
        return False

    def ttxc_json(self, res):
        if not res:
            return {}
        try:
            return res.json()
        except Exception:
            return {}

    def ttxc_finish_woauth(self, login_url):
        headers = {
            "Referer": "https://epay.10010.com/",
            "User-Agent": COMMON_CONSTANTS["MARKET_H5_UA"],
        }
        res = self.request("get", login_url, headers=headers, timeout=10)
        if not res:
            return False
        match = re.search(r'var token = "([^"]+)"', res.text or "")
        if not match:
            return False
        next_url = (
            "https://epay.10010.com/woauth2/after-collected-device-digest"
            f"?deviceDigestTraceId=&deviceDigestTokenId=&token={quote(match.group(1))}&source=app_sjyyt"
        )
        referer = login_url
        for _ in range(6):
            res = self.request("get", next_url, headers={"Referer": referer, "User-Agent": COMMON_CONSTANTS["MARKET_H5_UA"]}, allow_redirects=False, timeout=10)
            if not res:
                return False
            location = res.headers.get("Location", "")
            if not location:
                return res.status_code == 200
            referer = next_url
            next_url = location
        return False

    def ttxc_login(self, update_nick=True):
        if not self.ecs_token:
            self.onLine()
            if not self.ecs_token:
                self.log("通通乡村: 缺少 ecs_token，跳过")
                return False
        if not self.ttxc_init_ttgame():
            return False
        data = self.ttxc_post("/user/v1/login", auth=False, with_user=False, ecs=True)
        if data.get("code") != 0:
            self.log(f"通通乡村: 登录失败[{data.get('code')}]: {data.get('msg', '')}")
            return False
        user = data.get("data") or {}
        self.ttxc_user_id = user.get("userId", "")
        self.ttxc_token = data.get("token", "")
        self.ttxc_charge_level = user.get("chargeLevel") or {}
        self.ttxc_carbon = max(0, safe_int(self.ttxc_charge_level.get('carbonNum')))
        self.ttxc_seed_bag = None
        self.ttxc_newbie_list = user.get("newbieList")
        self.ttxc_nick_name = user.get("nickName") or ""
        if not self.ttxc_user_id or not self.ttxc_token:
            self.log("通通乡村: 登录响应缺少 userId/token")
            return False
        carbon = self.ttxc_charge_level.get("carbonNum", 0)
        eco = self.ttxc_charge_level.get("ecologyAmount", 0)
        self.log(f"通通乡村: 登录成功，碳能量{carbon}g，生态值{eco}", notify=True)
        if update_nick and not self.ttxc_nick_name and self.ttxc_newbie_done():
            self.ttxc_update_nick()
        return True

    def ttxc_update_nick(self):
        nick = (self.account_mobile or self.mobile or "")[-4:] or str(random.randint(1000, 9999))
        data = self.ttxc_post("/user/v1/updateNick", {"nickName": nick})
        if data.get("code") == 0:
            self.ttxc_nick_name = nick
            self.log(f"通通乡村: 已设置昵称 {nick}")
            return True
        self.log(f"通通乡村: 设置昵称失败[{data.get('code')}]: {data.get('msg', '')}")
        return False

    def ttxc_newbie_done(self):
        steps = getattr(self, "ttxc_newbie_list", None)
        return not isinstance(steps, list) or all(step in steps for step in TTXC_NEWBIE_STEPS)

    def ttxc_newbie_mark(self, step):
        target = []
        for item in TTXC_NEWBIE_STEPS:
            target.append(item)
            if item == step:
                break
        data = self.ttxc_post("/user/v1/newbie", {"newbieList": target, "type": 1})
        if data.get("code") == 0:
            self.ttxc_newbie_list = data.get("data") or target
            return True
        self.log(f"通通乡村: 新手步骤{step}失败[{data.get('code')}]: {data.get('msg', '')}")
        return False

    def ttxc_newbie_need(self, step):
        steps = getattr(self, "ttxc_newbie_list", None)
        return isinstance(steps, list) and step not in steps

    def ttxc_first_newbie_land(self, lands=None):
        lands = lands if lands is not None else self.ttxc_get_lands()
        active = next((land for land in lands if land.get("status") in [2, 3] and (land.get("plant") or {}).get("plantId")), None)
        if active:
            return active
        return next((land for land in lands if land.get("status") == 1), None)

    def ttxc_newbie_charge_land(self):
        lands = self.ttxc_get_lands()
        active = [land for land in lands if land.get("status") == 3 and (land.get("plant") or {}).get("plantId")]
        return next((land for land in active if str((land.get("plant") or {}).get("curLevel")) in ["0", "1"]), None) or (active[0] if active else None)

    def ttxc_harvest_land(self, land, newbie=False):
        if not land:
            return None
        plant = land.get("plant") or {}
        plant_id = plant.get("plantId")
        land_index = land.get("landIndex")
        if not plant_id or not land_index:
            return None
        if land.get("status") == 2 and TTXC_HARVEST_WAIT_SECONDS > 0:
            time.sleep(TTXC_HARVEST_WAIT_SECONDS)
        path = "/plant/v1/newHarvest" if newbie else "/plant/v1/harvest"
        data = self.ttxc_post(path, {"landIndex": land_index, "plantId": plant_id})
        if data.get("code") == 0:
            self.log(f"通通乡村: 地块{land_index}收获成功")
            return data.get("data") or {"landIndex": land_index, "status": 1, "plant": None}
        self.log(f"通通乡村: 地块{land_index}收获失败[{data.get('code')}]: {data.get('msg', '')}")
        return None

    def ttxc_newbie_task(self):
        if self.ttxc_newbie_done():
            return False
        need_farm = any(self.ttxc_newbie_need(step) for step in ["G03", "G03_2", "G04", "G05", "G09", "G10"])
        lands = self.ttxc_get_lands() if need_farm else []
        plant_id = ""
        current = self.ttxc_first_newbie_land(lands) if need_farm else None
        if need_farm:
            self.ttxc_post("/client/v1/plant/type", {})
            plant_id = self.ttxc_get_plant_id()
            if not plant_id:
                self.log("通通乡村: 新手任务缺少作物ID")
                return False
        if self.ttxc_newbie_need("G03") and not self.ttxc_newbie_mark("G03"):
            return False
        if self.ttxc_newbie_need("G03_2"):
            has_crop = current and current.get("status") in [2, 3] and (current.get("plant") or {}).get("plantId")
            if not has_crop:
                data = self.ttxc_post("/client/v1/plant/buy", {"plantId": plant_id, "gameCfgId": ""})
                if data.get("code") != 0:
                    self.log(f"通通乡村: 新手购买作物失败[{data.get('code')}]: {data.get('msg', '')}")
                    return False
            if not self.ttxc_newbie_mark("G03_2"):
                return False
        if self.ttxc_newbie_need("G04"):
            if not current or not current.get("landIndex"):
                self.log("通通乡村: 新手任务缺少可种植地块")
                return False
            if not (current.get("status") in [2, 3] and (current.get("plant") or {}).get("plantId")):
                data = self.ttxc_post("/plant/v1/planting", {"landIndex": current.get("landIndex"), "plantId": plant_id})
                if data.get("code") != 0:
                    self.log(f"通通乡村: 新手种植失败[{data.get('code')}]: {data.get('msg', '')}")
                    return False
                current = data.get("data") or {"landIndex": current.get("landIndex"), "status": 3, "plant": {"plantId": plant_id}}
            if not self.ttxc_newbie_mark("G04"):
                return False
        if self.ttxc_newbie_need("G05"):
            current = current if current and current.get("plant") else self.ttxc_first_newbie_land()
            current = self.ttxc_charge_land(current)
            if not current or not self.ttxc_newbie_mark("G05"):
                return False
        if self.ttxc_newbie_need("G09"):
            plant = (current or {}).get("plant") or {}
            level = str(plant.get("curLevel") or "")
            if not (current and current.get("status") == 3 and plant.get("plantId") and level in ["", "0", "1"]):
                current = self.ttxc_newbie_charge_land()
            current = self.ttxc_charge_land(current, mock=1)
            if not current or not self.ttxc_newbie_mark("G09"):
                return False
        if self.ttxc_newbie_need("G10"):
            current = current if current and current.get("plant") else self.ttxc_first_newbie_land()
            if not self.ttxc_harvest_land(current, newbie=True) or not self.ttxc_newbie_mark("G10"):
                return False
        if self.ttxc_newbie_need("G11") and not self.ttxc_newbie_mark("G11"):
            return False
        if self.ttxc_newbie_need("G12"):
            if not self.ttxc_nick_name and not self.ttxc_update_nick():
                return False
            if not self.ttxc_newbie_mark("G12"):
                return False
        self.log("通通乡村: 新手任务已完成")
        return True

    def ttxc_sign(self, is_query_only=False):
        info = self.ttxc_post("/client/v1/sign/info", {})
        code = (info.get("data") or {}).get("signinCode")
        if not code:
            self.log("通通乡村: 获取签到码失败")
            return
        user = self.ttxc_post("/client/v1/sign/user", {"code": code})
        last_time = str((user.get("data") or {}).get("lastSigninTime") or "")
        signed = last_time[:10] == datetime.now().strftime("%Y-%m-%d")
        if signed:
            self.log("通通乡村: 今日已签到", notify=True)
            return
        if is_query_only:
            self.log("通通乡村: 今日未签到", notify=True)
            return
        data = self.ttxc_post("/client/v1/sign/signIn", {"code": code})
        if data.get("code") == 0:
            sign_data = data.get("data") or {}
            keep_value = safe_int(sign_data.get("keepSigninValue") or sign_data.get("lastKeepSigninValue") or sign_data.get("totalSigninValue"))
            award_items = (info.get("data") or {}).get("awards") or []
            energy = 0
            for item in award_items:
                if item.get("awardType") == "KEEP" and safe_int(item.get("signinValue")) == keep_value:
                    energy = safe_int(item.get("carbonEnergyAmount"))
                    break
            if not energy:
                charge_level = data.get("chargeLevel") or {}
                before = safe_int(getattr(self, "ttxc_charge_level", {}).get("carbonNum"))
                after = safe_int(charge_level.get("carbonNum"))
                energy = max(after - before, 0)
            if data.get("chargeLevel"):
                self.ttxc_charge_level = data.get("chargeLevel") or self.ttxc_charge_level
            msg = f"通通乡村: 签到成功 +{energy}g" if energy else "通通乡村: 签到成功"
            self.log(msg, notify=True)
        else:
            self.log(f"通通乡村: 签到失败[{data.get('code')}]: {data.get('msg', '')}")

    def ttxc_get_tasks(self):
        data = self.ttxc_post("/client/v1/task/list", {})
        if data.get("code") != 0:
            self.log(f"通通乡村: 获取任务列表失败[{data.get('code')}]: {data.get('msg', '')}")
            return []
        tasks = []
        for group in data.get("data") or []:
            for task in group.get("taskList") or []:
                task["taskGroupName"] = group.get("taskGroupName", "")
                tasks.append(task)
        return tasks

    def ttxc_finish_task(self, task):
        task_id = task.get("taskCode")
        if not task_id:
            return False
        data = self.ttxc_post("/client/v1/task/finish", {"taskId": task_id})
        name = task.get("taskTitle", task_id)
        if data.get("code") == 0:
            reward = task.get("carbonEnergyAmount") or 0
            self.log(f"通通乡村: 领取[{name}]成功 +{reward}g")
            return True
        self.log(f"通通乡村: 领取[{name}]失败[{data.get('code')}]: {data.get('msg', '')}")
        return False

    def ttxc_do_task(self, task):
        data = self.ttxc_post("/client/v1/task/do", {"taskId": task.get("taskCode")})
        name = task.get("taskTitle", task.get("taskCode", ""))
        if data.get("code") == 0:
            self.log(f"通通乡村: 已执行[{name}]")
            return True
        self.log(f"通通乡村: 执行[{name}]失败[{data.get('code')}]: {data.get('msg', '')}")
        return False

    def ttxc_claim_ready_tasks(self, tasks, claimed=None):
        if claimed is None:
            claimed = set()
        count = 0
        for task in tasks:
            task_id = task.get("taskCode")
            if task.get("taskStatus") == "UNCLA" and task_id not in claimed:
                if self.ttxc_finish_task(task):
                    claimed.add(task_id)
                    count += 1
        return count

    def ttxc_do_jump_tasks(self, tasks):
        count = 0
        for task in tasks:
            if task.get("taskType") == "GAME" and task.get("taskStatus") == "UNDO" and task.get("jumpUrl"):
                if self.ttxc_do_task(task):
                    count += 1
                time.sleep(1)
        return count

    def ttxc_do_garbage_task(self, tasks):
        task = next((t for t in tasks if t.get("taskType") == "GAME" and t.get("taskStatus") == "UNDO" and "垃圾分类" in t.get("taskTitle", "")), None)
        if not task:
            return False
        start = self.ttxc_post("/user/v1/start", {})
        answer_no = (start.get("data") or {}).get("answerNo")
        if not answer_no:
            self.log("通通乡村: 垃圾分类开始失败")
            return False
        time.sleep(TTXC_GARBAGE_WAIT_SECONDS)
        data = self.ttxc_post("/user/v1/finish", {"answerNo": answer_no})
        if data.get("code") == 0:
            self.log("通通乡村: 垃圾分类已通关")
            return True
        self.log(f"通通乡村: 垃圾分类通关失败[{data.get('code')}]: {data.get('msg', '')}")
        return False

    def ttxc_prepare_newbie_energy(self, claimed=None):
        if claimed is None:
            claimed = set()
        self.ttxc_sign()
        tasks = self.ttxc_get_tasks()
        self.ttxc_claim_ready_tasks(tasks, claimed)
        self.ttxc_do_jump_tasks(tasks)
        self.ttxc_do_garbage_task(tasks)
        tasks = self.ttxc_get_tasks()
        self.ttxc_claim_ready_tasks(tasks, claimed)

    def ttxc_get_lands(self):
        level = getattr(self, 'ttxc_charge_level', {})
        land = safe_int(os.getenv('ltncLand')) or safe_int(level.get('land'))
        if land <= 0:
            rank = safe_int(level.get('level'), 1)
            land = 6 if rank >= 15 else 5 if rank >= 10 else 4
        data = self.ttxc_post("/plant/v1/user", {"land": land})
        if data.get("code") != 0:
            self.log(f"通通乡村: 获取土地失败[{data.get('code')}]: {data.get('msg', '')}")
            return []
        return data.get("data") or []

    def ttxc_get_plant_id(self):
        data = self.ttxc_post("/client/v1/plant/page", {"itemType": "SPE", "pageNum": 1, "pageSize": 20})
        items = (data.get("data") or {}).get("list") or []
        return items[0].get("itemNo", "") if items else ""

    def ttxc_plant_land(self, land_index, plant_id=None):
        plant_id = plant_id or self.ttxc_get_plant_id()
        if not plant_id or not land_index:
            return None
        if getattr(self, 'ttxc_seed_bag', None) is None:
            bag = self.ttxc_post('/user/v1/items')
            if bag.get('code') != 0 or not isinstance(bag.get('data'), list):
                self.log('通通乡村: 种子背包查询失败，暂停购种')
                return None
            self.ttxc_seed_bag = {item.get('itemId'): max(0, safe_int(item.get('count')))
                                  for item in bag['data'] if item.get('itemId')}
        seeds = self.ttxc_seed_bag.get(plant_id, 0)
        if seeds <= 0:
            carbon = getattr(self, 'ttxc_carbon', 0)
            if carbon < 150:
                self.log(f'通通乡村: 碳值{carbon}g，不足种子100g及一次充能50g，停止购种')
                return None
            bought = self.ttxc_post('/client/v1/plant/buy', {'plantId': plant_id, 'gameCfgId': ''})
            if bought.get('code') != 0:
                self.log('通通乡村: 购种失败 ' + str(bought.get('msg', '')))
                return None
            if not isinstance(bought.get('chargeLevel'), dict) and not isinstance((bought.get('data') or {}).get('chargeLevel'), dict):
                self.ttxc_carbon = max(0, carbon - 100)
            seeds = max(1, safe_int((bought.get('data') or {}).get('now'), 1))
            self.ttxc_seed_bag[plant_id] = seeds
        data = self.ttxc_post("/plant/v1/planting", {"landIndex": land_index, "plantId": plant_id})
        if data.get("code") == 0:
            self.ttxc_seed_bag[plant_id] = max(0, seeds - 1)
            self.log(f"通通乡村: 已在地块{land_index}种植作物")
            return {"landIndex": land_index, "status": 3, "plant": {"plantId": plant_id}}
        self.log(f"通通乡村: 地块{land_index}种植失败[{data.get('code')}]: {data.get('msg', '')}")
        return None

    def ttxc_ensure_planted_lands(self, lands, needed=None):
        active = [l for l in lands if l.get("status") in [2, 3] and (l.get("plant") or {}).get("plantId")]
        empty = [l for l in lands if l.get("status") == 1]
        if not empty:
            return active
        plant_id = self.ttxc_get_plant_id()
        if not plant_id:
            return active
        for land in empty:
            if needed is not None and len(active) >= needed:
                break
            planted = self.ttxc_plant_land(land.get("landIndex"), plant_id)
            if planted:
                active.append(planted)
        return active

    def ttxc_charge_land(self, land, mock=None):
        if not land:
            return False
        plant = land.get("plant") or {}
        plant_id = plant.get("plantId")
        land_index = land.get("landIndex")
        if not plant_id or not land_index:
            return False
        carbon = getattr(self, 'ttxc_carbon', 0)
        if mock is None and carbon < 50:
            self.log(f'通通乡村: 碳值{carbon}g不足一次充能，停止')
            return None
        data = self.ttxc_post("/plant/v1/charge", {"landIndex": land_index, "plantId": plant_id, "mock": mock})
        if data.get("code") == 0:
            if mock is None and not isinstance(data.get('chargeLevel'), dict) and not isinstance((data.get('data') or {}).get('chargeLevel'), dict):
                self.ttxc_carbon = max(0, carbon - 50)
            self.log(f"通通乡村: 地块{land_index}充能成功")
            result = data.get("data") or {}
            if result and not result.get("plant"):
                result["plant"] = plant
            return result or land
        self.log(f"通通乡村: 地块{land_index}充能失败[{data.get('code')}]: {data.get('msg', '')}")
        return None

    def ttxc_harvest_and_replant(self, land):
        harvested = self.ttxc_harvest_land(land)
        return self.ttxc_plant_land(land.get("landIndex")) if harvested and land else None

    def ttxc_grow_land_to_harvest(self, land):
        current = land
        if current.get("status") == 2:
            self.ttxc_harvest_and_replant(current)
            return
        charged = 0
        while current.get("status") == 3 and charged < TTXC_GROW_MAX_CHARGE_PER_LAND:
            current = self.ttxc_charge_land(current)
            if not current:
                return
            charged += 1
            if current.get("status") == 2:
                self.ttxc_harvest_and_replant(current)
                return
            if charged < TTXC_GROW_MAX_CHARGE_PER_LAND:
                time.sleep(1)
        if current.get("status") == 3:
            self.log(f"通通乡村: 地块{current.get('landIndex')}催熟达到上限，跳过")

    def ttxc_replace_land(self, lands, updated):
        land_index = updated.get("landIndex")
        for i, land in enumerate(lands):
            if land.get("landIndex") == land_index:
                lands[i] = updated
                return
        lands.append(updated)

    def ttxc_complete_charge_task(self, active, remaining):
        while remaining > 0:
            immature = [land for land in active if land.get("status") == 3 and (land.get("plant") or {}).get("plantId")]
            if not immature:
                self.log("通通乡村: 未成熟作物不足，提前结束10次充能补足")
                return
            progressed = False
            for land in immature:
                if remaining <= 0:
                    return
                result = self.ttxc_charge_land(land)
                if result:
                    self.ttxc_replace_land(active, result)
                    remaining -= 1
                    progressed = True
                time.sleep(1)
            if not progressed:
                self.log("通通乡村: 充能未成功，提前结束10次充能补足")
                return

    def ttxc_farm_tasks(self, tasks):
        charge_task = next((t for t in tasks if "10次作物充能" in t.get("taskTitle", "")), None)
        land_task = next((t for t in tasks if "三块不同" in t.get("taskTitle", "")), None)
        harvest_task = next((t for t in tasks if "收获一次作物" in t.get("taskTitle", "")), None)
        if not charge_task and not land_task and not harvest_task:
            return
        charge_pending = charge_task if (charge_task or {}).get("taskStatus") == "UNDO" else None
        land_pending = land_task if (land_task or {}).get("taskStatus") == "UNDO" else None
        harvest_pending = harvest_task if (harvest_task or {}).get("taskStatus") == "UNDO" else None
        if not charge_pending and not land_pending and not harvest_pending:
            return
        lands = self.ttxc_get_lands()
        active = self.ttxc_ensure_planted_lands(lands)
        need_land = max(safe_int((land_pending or {}).get("finishValue")) - safe_int((land_pending or {}).get("doneValue")), 0)
        if harvest_pending and not charge_pending and not land_pending:
            for land in active:
                if land.get("status") == 2:
                    self.ttxc_harvest_and_replant(land)
        if not active:
            self.log("通通乡村: 没有可充能作物")
            return
        charged = 0
        for i, land in enumerate(active[:need_land]):
            result = self.ttxc_charge_land(land)
            if result:
                active[i] = result
                charged += 1
                time.sleep(1)
        need_charge = max(safe_int((charge_pending or {}).get("finishValue")) - safe_int((charge_pending or {}).get("doneValue")) - charged, 0)
        self.ttxc_complete_charge_task(active, need_charge)
        for land in active:
            self.ttxc_grow_land_to_harvest(land)

    def ttxc_energy_farm(self):
        self.log('通通乡村: 能量换金币模式')
        for _ in range(200):
            lands = self.ttxc_get_lands()
            if not lands:
                return
            harvested = False
            for land in lands:
                if land.get('status') == 2:
                    harvested = self.ttxc_harvest_land(land) or harvested
            if harvested:
                lands = self.ttxc_get_lands()
            active = self.ttxc_ensure_planted_lands(lands)
            progressed = False
            for land in active:
                if land.get('status') != 3:
                    continue
                result = self.ttxc_charge_land(land)
                if result:
                    progressed = True
                time.sleep(1)
            if not progressed:
                self.log('通通乡村: 本轮无成功充能，结束能量换金币')
                return

    def ttxc_task(self, is_query_only=False):
        self.log("==== 通通乡村 ====")
        try:
            if not self.ttxc_login(update_nick=not is_query_only):
                return
            claimed = set()
            mode = os.getenv('ltnc', '2').strip()
            if mode not in ('0', '1', '2'):
                mode = '2'
            if not is_query_only and mode == '2':
                if not self.ttxc_newbie_done():
                    self.ttxc_prepare_newbie_energy(claimed)
                if not self.ttxc_newbie_done() and not self.ttxc_newbie_task():
                    return
            self.ttxc_sign(is_query_only=is_query_only)
            if not is_query_only and mode == '1':
                self.ttxc_energy_farm()
                return
            tasks = self.ttxc_get_tasks()
            if is_query_only:
                todo = sum(1 for t in tasks if t.get("taskStatus") == "UNDO")
                claim = sum(1 for t in tasks if t.get("taskStatus") == "UNCLA")
                self.log(f"通通乡村: 待做{todo}个，可领取{claim}个", notify=True)
                return
            self.ttxc_claim_ready_tasks(tasks, claimed)
            self.ttxc_do_jump_tasks(tasks)
            self.ttxc_do_garbage_task(tasks)
            if mode == '2':
                self.ttxc_farm_tasks(tasks)
            else:
                self.log('通通乡村: ltnc=0，仅做任务攒能量')
            tasks = self.ttxc_get_tasks()
            self.ttxc_claim_ready_tasks(tasks, claimed)
        except Exception as e:
            self.log(f"通通乡村异常: {e}")

    def aiting_get_aes(self, data, key):
        iv_str = "16-Bytes--String"
        key_bytes = key[:16].encode('utf-8')
        iv_bytes = iv_str[:16].encode('utf-8')
        text = json.dumps(data, separators=(',', ':')) if isinstance(data, (dict, list)) else str(data)
        padded_data = pad(text.encode('utf-8'), 16)
        cipher = AES.new(key_bytes, AES.MODE_CBC, iv_bytes)
        ciphertext = cipher.encrypt(padded_data)
        hex_str = ciphertext.hex()
        return base64.b64encode(hex_str.encode('utf-8')).decode('utf-8')


    def aiting_md5(self, text):
        return hashlib.md5(text.encode('utf-8')).hexdigest()



    def aiting_nonce(self):
        return ''.join(random.choices(string.ascii_letters + string.digits, k=13))






    def aiting_woread_login(self, phone):
        phone_enc = self.aiting_get_aes(phone, WOREAD_KEY)
        timestamp = datetime.now().strftime("%Y%m%d%H%M%S")
        inner_data = {"phone": phone_enc, "timestamp": timestamp}
        sign_result = self.aiting_get_aes(inner_data, WOREAD_KEY)
        url = "https://10010.woread.com.cn/ng_woread_service/rest/account/login"
        body = {"sign": sign_result}
        headers = {
            "User-Agent": "lian tong ai ting/8.0.3 (iPhone; iOS 16.6; Scale/3.00)",
            "accesstoken": "",
            "Content-Type": "application/json;charset=UTF-8",
            "Origin": "https://10010.woread.com.cn"
        }
        res = self.session.post(url, json=body, headers=headers, timeout=15).json()
        if res.get("code") == "0000":
            self.aiting_read_userinfo = res.get("data") or {}
            return res.get("data", {}).get("token")
        self.log(f"爱听登录: 沃阅读登录失败 - {response_summary(res)}")
        return None



    def aiting_login_flow(self):
        self.log("爱听任务: 正在执行登录流程...")
        self.aiting_track_uuid = str(uuid.uuid4())
        self.aiting_seed_cookies()
        woread_token = self.aiting_woread_login(self.mobile)
        if not woread_token: return False
        self.aiting_woread_token = woread_token
        self.aiting_base_userid = self.aiting_read_userinfo.get('userid')
        if not self.aiting_base_userid:
            return False
        stamp = str(int(time.time() * 1000))
        appkey = self.session.post('https://pcc.woread.com.cn/oauth/client/appkey', json={
            'clientSource': 37, 'clientId': 'YTA4MDk4M2EzZjM0YWNmZTIzNDFlY2ViYjg2NDQwMTE=',
            'source': 37, 'timestamp': stamp,
            'sign': self.aiting_md5(f'clientId=ios&clientSource=37&source=37&timestamp={stamp}&key=7ZxQ9rT3wE5sB2dF'),
        }, headers={'User-Agent': 'lian tong ai ting/8.0.3 (iPhone; iOS 16.6; Scale/3.00)',
                    'Content-Type': 'application/json', 'Accept-Language': 'zh-Hans-HK;q=1'}, timeout=15).json()
        if appkey.get('code') != '0000' or not appkey.get('key'):
            self.log('爱听登录: appkey 获取失败 ' + response_summary(appkey))
            return False
        self.aiting_jwt = appkey['key']
        ticket_response = self.aiting_pcc_request('getInfoTicket')
        if ticket_response.get('code') != '0000' or not isinstance(ticket_response.get('message'), str):
            self.log('爱听登录: getInfoTicket 失败 ' + response_summary(ticket_response))
            return False
        parsed = urlparse(ticket_response['message'])
        params = parse_qs(parsed.query)
        self.aiting_biz_ticket = params.get('ticket', [''])[0]
        self.aiting_distribute_id = params.get('distributeId', [''])[0]
        self.aiting_pageid = next((part for part in parsed.path.split('/') if re.fullmatch(r's\d+', part)), '')
        self.aiting_partners_id = (params.get('partnersId') or params.get('partnersid') or ['1564'])[0]
        self.aiting_client_type = 'aiting_ios'
        self.aiting_well_url = ticket_response['message']
        self.aiting_secretKey = None
        if not all((self.aiting_biz_ticket, self.aiting_pageid)):
            self.log('爱听登录: 积分入口参数不完整')
            return False
        self.aiting_h5_ticket()
        self.log('爱听任务: 新版积分入口登录成功')
        return True

    def aiting_seed_cookies(self):
        city = next((item for item in self.city_info if isinstance(item, dict)), {})
        self.aiting_pro_code = str(city.get('proCode') or '036')
        self.aiting_city_code = str(city.get('cityCode') or '')
        location = (f'{self.aiting_pro_code}|{self.aiting_city_code}|90063345|-99'
                    if self.aiting_city_code else self.aiting_pro_code)
        cookies = {
            'PvSessionId': datetime.now().strftime('%Y%m%d%H%M%S') + self.aiting_track_uuid.upper(),
            'devicedId': self.aiting_track_uuid.upper(), 'c_mobile': self.mobile, 'u_account': self.mobile,
            'c_version': 'iphone_c@13.0200', 'city': location, 'ecs_token': self.ecs_token,
            't3_token': getattr(self, 't3_token', ''), 'login_type': '01', 'channel': 'GGPD', 'random_login': '0',
        }
        for name, value in cookies.items():
            if value:
                self.session.cookies.set(name, str(value), domain='.10010.com')

    def aiting_h5_ticket(self):
        target = (f'https://m.jf.10010.com/ts-mobile/well/{self.aiting_pageid}'
                  f'?partnersId={self.aiting_partners_id}&clientType=jfshop1')
        headers = {'User-Agent': self.aiting_jf_headers()['User-Agent'],
                   'Referer': 'https://img.client.10010.com/',
                   'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8'}
        try:
            response = self.session.get(
                'https://m.client.10010.com/mobileService/openPlatform/openPlatLineNew.htm',
                params={'to_url': target}, headers=headers, allow_redirects=False, timeout=15,
            )
            location = response.headers.get('Location', '')
            ticket = parse_qs(urlparse(location).query).get('ticket', [''])[0]
            if ticket:
                self.session.get(location, headers=headers, timeout=15)
                self.aiting_biz_ticket = ticket
                self.aiting_well_url = location
                self.aiting_client_type = 'jfshop1'
                self.log('爱听任务: H5积分会话已建立')
                return True
        except Exception as e:
            self.log(f'爱听任务: H5换票异常 {type(e).__name__}')
        self.log('爱听任务: H5换票失败，使用PCC票据和对应客户端')
        return False

    def aiting_pcc_request(self, action, task_type=None):
        stamp = str(int(time.time() * 1000))
        userid, token = self.aiting_base_userid, self.aiting_woread_token
        extra = f'&type={task_type}' if task_type is not None else ''
        sign = self.aiting_md5(f'source=37&timestamp={stamp}&token={token}{extra}&userid={userid}&key=woread!@#qwe1234')
        payload = {'sign': sign, 'userid': userid, 'source': 37, 'timestamp': stamp, 'token': token}
        if task_type is not None:
            payload['type'] = task_type
        rid = str(uuid.uuid4()).upper()
        plain = f'ios{userid}{rid}'.encode()
        cipher = AES.new(bytes(16), AES.MODE_CBC, b'16-Bytes--String')
        cc = base64.b64encode(cipher.encrypt(pad(plain, AES.block_size)).hex().encode()).decode()
        statistics = (f'channelid=28020001&uuid={rid}&osversion=iOS16.6&clientallid=000000100000000000288.0.3'
                      f'&userid={userid}&version=000000100000000000288.0.3&versionname=8.0.3'
                      f'&useraccount=5@MZTw@0COqE79S4hItn&terminalName=apple|iPhone15,2&nettypename=wifi'
                      f'&ip=192.168.1.1&ueid={rid}&clientconfirm={cc}')
        nonce = self.aiting_nonce()
        request_id = self.aiting_md5(f'jwt={self.aiting_jwt}&nonestr={nonce}&osversion=iOS16.6'
                                    f'&terminalName=apple|iPhone15,2&timestamp={stamp}&key=46iCw24ewAZbNkK6')
        headers = {'User-Agent': 'lian tong ai ting/8.0.3 (iPhone; iOS 16.6; Scale/3.00)',
                   'Content-Type': 'application/json', 'Accept-Language': 'zh-Hans-HK;q=1',
                   'AuthorizationClient': f'Bearer {self.aiting_jwt}', 'nonestr': nonce,
                   'statisticsinfo': statistics, 'requerttime': stamp, 'requertid': request_id}
        return self.session.post(f'https://pcc.woread.com.cn/activity/rest/unicom/points/{action}',
                                 json=payload, headers=headers, timeout=15).json()


    def jf_get_task_detail(self, ticket):
        url = "https://m.jf.10010.com/jf-external-application/jftask/taskDetail"
        headers = self.aiting_jf_headers(with_signature=True)
        if not headers:
            return []
        try:
            response = self.session.post(url, json={}, headers=headers)
        except Exception as e:
            self.log(f"爱听任务: 积分任务列表请求异常: {e}")
            return []
        if response is None:
            self.log("爱听任务: 积分任务列表无响应")
            return []
        try:
            res = response.json()
        except Exception:
            self.log(f"爱听任务: 积分任务列表响应非JSON (状态码{getattr(response, 'status_code', '未知')})")
            return []
        if res.get('code') != '0000':
            self.log(f"爱听任务: 积分任务列表失败 - {response_summary(res)}")
            return []
        return (res.get("data") or {}).get("taskDetail", {}).get("taskList", [])

    def jf_to_finish(self, ticket, task_code):
        url = "https://m.jf.10010.com/jf-external-application/jftask/toFinish"
        headers = self.aiting_jf_headers(with_signature=True)
        if not headers:
            return False
        try:
            response = self.session.post(
                url,
                json={'taskCode': task_code},
                headers=headers,
            )
        except Exception as e:
            self.log(f"爱听任务: 积分任务提交异常: {e}")
            return False
        if response is None:
            self.log("爱听任务: 积分任务提交无响应")
            return False
        try:
            res = response.json()
        except Exception:
            self.log(f"爱听任务: 积分任务提交响应非JSON (状态码{getattr(response, 'status_code', '未知')})")
            return False
        self.log(f"爱听任务: 积分任务提交 - {response_summary(res)}")
        return isinstance(res, dict) and res.get('code') == "0000" and bool(res.get('data'))

    def jf_sign(self, ticket, task_code):
        url = "https://m.jf.10010.com/jf-external-application/uasptask/sign"
        headers = self.aiting_jf_headers(with_signature=True)
        if not headers:
            return False
        try:
            response = self.session.post(
                url,
                json={'taskCode': task_code, 'remindEnabled': '1'},
                headers=headers,
            )
        except Exception as e:
            self.log(f"爱听任务: 积分签到异常: {e}")
            return False
        if response is None:
            self.log("爱听任务: 积分签到无响应")
            return False
        try:
            res = response.json()
        except Exception:
            self.log(f"爱听任务: 积分签到响应非JSON (状态码{getattr(response, 'status_code', '未知')})")
            return False
        if isinstance(res, dict) and res.get('code') == "0000":
            self.log(f"爱听任务: 积分签到 - {res.get('msg') or '成功'}")
            return True
        if isinstance(res, dict):
            self.log(f"爱听任务: 积分签到返回 - {res.get('desc') or res.get('msg') or response_summary(res)}")
        return False

    def jf_pop_up(self, ticket):
        url = "https://m.jf.10010.com/jf-external-application/jftask/popUp"
        try:
            response = self.session.post(url, json={}, headers=self.aiting_jf_headers())
        except Exception as e:
            self.log(f"爱听任务: 积分弹窗请求异常: {e}")
            return {}
        if response is None:
            self.log("爱听任务: 积分弹窗无响应")
            return {}
        try:
            res = response.json()
        except Exception:
            self.log(f"爱听任务: 积分弹窗响应非JSON (状态码{getattr(response, 'status_code', '未知')})")
            return {}
        if isinstance(res, dict):
            if res.get('code') == "0000" and res.get('data', {}).get('score'):
                self.log(f"爱听任务: 获得 {res['data']['score']}", notify=True)
            elif res.get('code') != "0000":
                self.log(f"爱听任务: 积分弹窗返回 - {res.get('desc') or response_summary(res)}")
        return res

    def aiting_track_click(self, task_code, receive=False):
        href = self.aiting_referer()
        if receive:
            stc = f'去领取_读听看4分钟_{task_code}气泡'
            path = 'index-module_bubble__3ep8K1index-module_centerArea__3pH871y610zrzwew1mobileApp0well-main0app'
        else:
            stc = f'联通爱看-登录并读听看4分钟_{task_code}'
            path = 'index-module_subBtn__1yRN30index-module_itemRight__2-GCb2index-module_item__3FeeP0index-module_wrap__2RO7g0index-module_box__3i61K1index-module_boxB__3Mdmj0fcjj'
        params = {'domain': 'm.jf.10010.com', 'href': href, 'operation': 'click', 'nodename': 'DIV',
                  'path': path, 'stc': stc, 't': str(int(time.time() * 1000)), 'uuid': self.aiting_track_uuid}
        city = (f'{self.aiting_pro_code}|{self.aiting_city_code}'
                if self.aiting_city_code else self.aiting_pro_code)
        headers = {'User-Agent': self.aiting_jf_headers()['User-Agent'], 'Referer': href}
        try:
            self.session.get('https://m.jf.10010.com/jf-log/action',
                             params=dict(params, localUrl='https://img.client.10010.com/',
                                         citycode=city, jfuser=f'{self.mobile}|||10'), headers=headers, timeout=10)
        except Exception as e:
            self.log(f'爱听任务: 点击记录异常 {type(e).__name__}')
        try:
            self.session.post('https://m.jf.10010.com/jf-log/2.gif',
                              params=dict(params, localUrl=href, jfuser='|'), headers=headers, timeout=10)
        except Exception as e:
            self.log(f'爱听任务: 点击像素记录异常 {type(e).__name__}')

    def aiting_receive(self, task_code):
        headers = self.aiting_jf_headers(with_signature=True)
        if not headers:
            return False
        result = self.session.post('https://m.jf.10010.com/jf-external-application/jftask/receive',
                                   json={'taskCode': task_code}, headers=headers, timeout=15).json()
        if result.get('code') == '0000':
            self.log(f"爱听任务: 领取积分 {(result.get('data') or {}).get('score') or '成功'}", notify=True)
            return True
        if '奖励类型为自动发放' in response_summary(result):
            self.log('爱听任务: 奖励自动发放，以任务进度和积分回查为准')
            return False
        self.log(f'爱听任务: 领取积分失败 - {response_summary(result)}')
        return False

    def aiting_activate_reading(self):
        stamp = str(int(time.time() * 1000))
        signature = self.aiting_md5('100000027k1HcDL8RKvc' + stamp)
        url = f'https://10010.woread.com.cn/ng_woread_service/rest/app/auth/10000002/{stamp}/{signature}'
        headers = {'User-Agent': 'lian tong ai ting/8.0.3 (iPhone; iOS 16.6; Scale/3.00)',
                   'Content-Type': 'application/json;charset=utf-8', 'accesstoken': ''}
        response = self.session.post(url, headers=headers, timeout=15, json={
            'sign': self.aiting_get_aes({'timestamp': datetime.now().strftime('%Y%m%d%H%M%S')}, '1234567890abcdef'),
        }).json()
        access_token = (response.get('data') or {}).get('accesstoken')
        if response.get('code') == '0000' and access_token:
            self.aiting_read_access_token = access_token
            return True
        self.log(f'爱听任务: 阅读激活失败 - {response_summary(response)}')
        return False

    def aiting_read_points(self, task_code='s806833237720745984', need=2):
        user = getattr(self, "aiting_read_userinfo", {})
        if not all(user.get(key) for key in ("userid", "token", "userindex", "verifycode")):
            self.log("爱听任务: 缺少阅读登录上下文，跳过阅读上报")
            return
        headers = {
            "Content-Type": "application/json;charset=UTF-8",
            "User-Agent": "lian tong ai ting/8.0.3 (iPhone; iOS 16.6; Scale/3.00)",
        }
        base = "https://10010.woread.com.cn/ng_woread_service/rest"

        def submit(path, payload):
            payload.update({
                "timestamp": datetime.now().strftime("%Y%m%d%H%M%S"),
                "token": user["token"], "userId": user["userid"],
                "userIndex": safe_int(user["userindex"]),
                "userAccount": user.get("phone") or self.mobile,
                "verifyCode": user["verifycode"],
            })
            return self.session.post(base + path, json={"sign": self.woread_encrypt(payload)}, headers=headers, timeout=20).json()

        try:
            if not self.aiting_activate_reading():
                return
            headers['accesstoken'] = self.aiting_read_access_token
            opened = submit("/basics/newreadadd?cntindex=495589&catid=120697&chapterseno=7", {
                "userid": user["userid"], "cntindex": 495589, "chapterallindex": 42332652,
                "cnttype": 1, "cntname": "纯阳战神", "chaptertitle": "第7章 恶心的苍蝇小人", "readtype": 1,
            })
            self.log(f"爱听任务: 阅读记录 {response_summary(opened)}")
            if opened.get('code') != '0000':
                return
            payload = {'readTime': 2, 'cntIndex': '495589', 'cntType': 1, 'catid': '119010',
                       'pageIndex': '10843', 'cardid': '12540', 'cntindex': '495589', 'cnttype': '1',
                       'chapterallindex': 42332652, 'chapterseno': 7, 'channelid': '18002061',
                       'chapterid': '10495589007', 'readtype': 1, 'isend': '0'}
            for index in range(need):
                last_submission = getattr(self, 'aiting_last_read_submission_time', None)
                wait = max(0, 121 - int(time.monotonic() - last_submission)) if last_submission is not None else 0
                if wait:
                    self.log(f'爱听任务: 等待{wait}秒后继续阅读')
                    time.sleep(wait)
                result = submit('/history/addReadTime', dict(payload))
                self.aiting_last_read_submission_time = time.monotonic()
                self.log(f'爱听任务: 阅读时长 {index + 1}/{need} ' + response_summary(result))
                if result.get('code') != '0000':
                    break
                try:
                    int((result.get('data') or {}).get('num'))
                except (TypeError, ValueError):
                    self.log('爱听任务: 阅读响应缺少累计档数，停止领取')
                    break
                time.sleep(random.uniform(1, 2))
                self.jf_to_finish(self.aiting_biz_ticket, task_code)
                self.aiting_track_click(task_code, receive=True)
                self.aiting_receive(task_code)
        except Exception as e:
            self.log(f"爱听任务: 阅读上报异常 {type(e).__name__}")


    def aiting_task(self, is_query_only=False):
        self.log("==== 联通爱听 ====")
        if not self.aiting_login_flow():
            self.log("爱听任务: 登录失败，跳过")
            return
        self.log("爱听任务: 登录成功，正在获取任务列表...")
        try:
            self.aiting_query_integral()
        except: pass
        task_list = self.jf_get_task_detail(self.aiting_biz_ticket)
        safe_tasks = [t for t in task_list if str(t.get('taskType', '')) == '4'
                      or '签到' in t.get('taskName', '')
                      or t.get('taskCode') == 's806833237720745984'
                      or t.get('taskName', '').strip() in ('登录并读听看4分钟', '[赚积分]联通爱看-登录并读听看4分钟',
                                                          '联通爱看-登录并读听看4分钟（限时福利）')]
        if not is_query_only and not any(t.get('taskCode') == 's806833237720745984' for t in safe_tasks):
            safe_tasks.append({'taskCode': 's806833237720745984', 'taskName': '上游阅读积分',
                               'taskType': '2', 'needCount': 2, 'finishCount': 0})
            self.log('爱听任务: 上游阅读任务未列出，将单独核验激活状态')
        if safe_tasks:
            self.log(f"爱听任务: 提取到 {len(safe_tasks)} 个任务")
        done_list = [t for t in safe_tasks if int(t.get('finish') or 0) == 1]
        printed_names = set()
        for t in done_list:
             name = t.get('taskName')
             if name not in printed_names:
                 self.log(f"爱听任务: 已完成[{name}] {t.get('finishCount')}/{t.get('needCount')}")
                 printed_names.add(name)
        self.log(f"爱听任务: 执行前完成 {len(done_list)}/{len(safe_tasks)} 个任务")
        if not safe_tasks:
            self.log("爱听任务: 未取得可执行的签到或阅读任务")
            if is_query_only:
                self.log("爱听任务: [查询模式] 跳过任务执行...")
            return
        self.log(f"爱听任务: 尝试执行 {len(safe_tasks)} 个任务")
        if is_query_only:
            self.log("爱听任务: [查询模式] 跳过任务执行...")
            return
        seen_task_codes = set()
        for task in safe_tasks:
            task_code = task.get('taskCode')
            if not task_code or task_code in seen_task_codes:
                continue
            seen_task_codes.add(task_code)
            finish_text = str(task.get('finishText') or '')
            if any(word in finish_text for word in ('已领取', '已结束')):
                continue
            task_type = str(task.get('taskType', ''))
            self.log(f"爱听任务: 执行[{task.get('taskName')}] 类型 {task_type or '未知'}")
            if task_type == '4' or "签到" in task.get('taskName', ''):
                if '已完成' not in finish_text and safe_int(task.get('finish')) != 1:
                    self.jf_sign(self.aiting_biz_ticket, task_code)
            else:
                need = max(0, (safe_int(task.get('needCount')) or 2) - safe_int(task.get('finishCount')))
                if '已完成' in finish_text or safe_int(task.get('finish')) == 1 or not need:
                    self.aiting_receive(task_code)
                else:
                    if not self.jf_to_finish(self.aiting_biz_ticket, task_code):
                        self.log(f'爱听任务: 阅读任务 {task_code} 未激活，本轮跳过阅读')
                        continue
                    self.aiting_track_click(task_code)
                    time.sleep(random.uniform(1, 2))
                    self.aiting_read_points(task_code, need)
            time.sleep(random.uniform(1, 2))
        self.jf_pop_up(self.aiting_biz_ticket)
        after_tasks = [t for t in self.jf_get_task_detail(self.aiting_biz_ticket) if "邀请" not in t.get('taskName', '')]
        after_done = [t for t in after_tasks if int(t.get('finish') or 0) == 1]
        self.log(f"爱听任务: 执行后完成 {len(after_done)}/{len(after_tasks)} 个任务")
        for t in after_tasks:
            self.log(f"爱听任务: {t.get('taskName')} - {t.get('finishCount')}/{t.get('needCount')} finish={t.get('finish')}")
        try:
            self.aiting_query_integral()
        except: pass

    def wostore_cloud_get_ticket(self):
        if not getattr(self, 'ecs_token', ''):
            self.log("沃云手机: 缺少 ecs_token，无法获取入口 Ticket")
            return ""
        city_code = ""
        if self.city_info and isinstance(self.city_info, list):
            city_code = str((self.city_info[0] or {}).get("cityCode") or "")
        headers = {
            "User-Agent": "ChinaUnicom4.x/12.11 (com.chinaunicom.mobilebusiness; build:36; iOS 16.6.0) Alamofire/4.7.3 unicom{version:iphone_c@12.1100}",
            "Accept": "*/*",
            "Accept-Encoding": "gzip;q=1.0, compress;q=0.5",
            "Content-Type": "application/x-www-form-urlencoded",
            "Accept-Language": "zh-Hans-CN;q=1.0, en-CN;q=0.9",
            "Cookie": (
                f"ecs_token={self.ecs_token};t3_token={getattr(self, 't3_token', '')};"
                f"PvSessionId={datetime.now().strftime('%Y%m%d%H%M%S')}{self.uuid};devicedId={self.uuid};"
                f"c_mobile={self.account_mobile or self.mobile};c_version=iphone_c@12.1100;city=036|{city_code}|90063345|-99;"
            ),
        }
        try:
            res = self.session.get(
                "https://m.client.10010.com/edop_ng/getTicketByNative",
                params={"token": self.ecs_token, "appId": "edop_unicom_68e8fa69"},
                headers=headers,
                timeout=20,
            ).json()
            if res.get("rsp_code") == "0000" and res.get("ticket"):
                return res.get("ticket")
            self.log(f"沃云手机: 获取入口 Ticket 失败 - {res.get('rsp_desc') or res.get('msg') or pretty_json(res)}")
        except Exception as e:
            self.log(f"沃云手机: 获取入口 Ticket 异常 {e}")
        return ""

    def wostore_cloud_login(self, ticket):
        try:
            res = self.session.post(
                "https://uphone.wostore.cn/h5api/token-service/getTokenByTicket",
                data=json.dumps({"ticket": ticket, "channel": "ST-Wode"}),
                headers={
                    "User-Agent": "ChinaUnicom4.x/12.11 (com.chinaunicom.mobilebusiness; build:36; iOS 16.6.0) Alamofire/4.7.3 unicom{version:iphone_c@12.1100}",
                    "Accept": "*/*",
                    "Accept-Encoding": "gzip;q=1.0, compress;q=0.5",
                    "Content-Type": "application/json",
                    "channel": "ST-Wode",
                    "X-Tingyun": "c=A|uBuVhVARE0A",
                    "source": "4",
                    "os": "H5",
                    "Accept-Language": "zh-Hans-CN;q=1.0, en-CN;q=0.9",
                    "channelCode": "ST-Wode",
                },
                timeout=20,
                verify=False,
            ).json()
            if str(res.get("code")) == "200" and res.get("data"):
                self.log("沃云手机: 云手机Token获取成功")
                return {"cloud_token": res.get("data")}
            self.log(f"沃云手机: 获取Token失败 - {res.get('msg') or pretty_json(res)}")
        except Exception as e:
            self.log(f"沃云手机: 登录异常 {e}")
        return None

    def wostore_cloud_h5_headers(self, cloud_token=None):
        return {
            "Accept": "application/json, text/plain, */*",
            "Accept-Encoding": "gzip, deflate, br",
            "Accept-Language": "zh-CN,zh-Hans;q=0.9",
            "Connection": "keep-alive",
            "Content-Type": "application/json",
            "User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 16_6 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/15E148 MicroMessenger/8.0.57(0x18003930) NetType/WIFI Language/zh_CN",
            "Host": "h5forphone.wostore.cn",
            "X-Requested-With": "XMLHttpRequest",
            **({"Authorization": cloud_token} if cloud_token else {}),
        }

    def wostore_cloud_activity_headers(self, user_token=""):
        return {
            "Accept": "application/json, text/plain, */*",
            "Accept-Encoding": "gzip, deflate, br",
            "Accept-Language": "zh-CN,zh-Hans;q=0.9",
            "Connection": "keep-alive",
            "Content-Type": "application/json",
            "User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 16_6 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/15E148 MicroMessenger/8.0.57(0x18003930) NetType/WIFI Language/zh_CN",
            "Host": "uphone.wostore.cn",
            "Origin": "https://uphone.wostore.cn",
            "Sec-Fetch-Dest": "empty",
            "Sec-Fetch-Mode": "cors",
            "Sec-Fetch-Site": "same-origin",
            "X-USR-TOKEN": user_token,
        }

    def wostore_cloud_headers(self, user_token):
        return {
            "Accept": "application/json, text/plain, */*",
            "Accept-Encoding": "gzip, deflate, br",
            "Accept-Language": "zh-CN,zh-Hans;q=0.9",
            "Connection": "keep-alive",
            "Content-Type": "application/json",
            "User-Agent": "ChinaUnicom.x CFNetwork iOS/16.3.1 unicom{version:iphone_c@13.0100}",
            "Authorization": user_token,
        }

    def wostore_cloud_bucp_get(self, path, user_token):
        url = f"https://uphone.wo-adv.cn/bucp{path}"
        try:
            return self.session.get(url, headers=self.wostore_cloud_headers(user_token), timeout=WOSTORE_CLOUD_TIMEOUT).json()
        except Exception as e:
            self.log(f"沃云手机: 请求异常 {e}")
            return {}

    def wostore_cloud_bucp_post(self, path, user_token, payload=None):
        url = f"https://uphone.wo-adv.cn/bucp{path}"
        try:
            return self.session.post(url, json=payload or {}, headers=self.wostore_cloud_headers(user_token), timeout=WOSTORE_CLOUD_TIMEOUT).json()
        except Exception as e:
            self.log(f"沃云手机: 请求异常 {e}")
            return {}

    def wostore_cloud_activity_post(self, path, payload, user_token="", label="云手机请求"):
        url = f"https://uphone.wostore.cn{path}"
        try:
            return self.session.post(
                url,
                data=json.dumps(payload, ensure_ascii=False),
                headers=self.wostore_cloud_activity_headers(user_token),
                timeout=WOSTORE_CLOUD_TIMEOUT,
            ).json()
        except Exception as e:
            self.log(f"沃云手机: {label}异常 {e}")
            return {}

    def wostore_cloud_user_info(self, cloud_token):
        res = self.wostore_cloud_bucp_get("/servers/system/user/getAppUserInfo", cloud_token)
        if str(res.get("code")) == "200":
            data = res.get("data") or {}
            name = data.get("nickName") or data.get("userName") or data.get("phoneNumber") or data.get("mobile")
            if name:
                self.log(f"沃云手机: 当前用户 {mask_str(name)}")
        else:
            self.log(f"沃云手机: 用户信息查询失败 - {res.get('msg') or pretty_json(res)}")
        return res

    def wostore_cloud_point_info(self, cloud_token):
        res = self.wostore_cloud_bucp_get("/servers/order/user-point/point-info", cloud_token)
        if str(res.get("code")) == "200":
            data = res.get("data") or {}
            point = data.get("balanceScoreNum") or data.get("totalPoint") or data.get("point") or data.get("availablePoint")
            if point is not None:
                self.log(f"沃云手机: 当前积分 {point}", notify=True)
        else:
            self.log(f"沃云手机: 积分查询失败 - {res.get('msg') or pretty_json(res)}")
        return res

    def wostore_cloud_sign(self, cloud_token):
        res = self.session.post(
            "https://h5forphone.wostore.cn/h5forphone/activity/signIn",
            data=json.dumps({"accesstoken": cloud_token}),
            headers=self.wostore_cloud_h5_headers(cloud_token),
            timeout=WOSTORE_CLOUD_TIMEOUT,
        ).json()
        self.log(f"沃云手机: 签到：{res.get('msg', '未知')}", notify=True)
        return res

    def wostore_cloud_sign_rewards(self, cloud_token):
        res = self.session.post(
            "https://h5forphone.wostore.cn/h5forphone/activity/signInRightList",
            data=json.dumps({"accesstoken": cloud_token}),
            headers=self.wostore_cloud_h5_headers(cloud_token),
            timeout=WOSTORE_CLOUD_TIMEOUT,
        ).json()
        for item in (res.get("data") or {}).get("goodsList", []):
            if item.get("state") == "":
                self.wostore_cloud_receive_sign_reward(cloud_token, item.get("name", ""), item.get("activityOrderId", ""))
        return res

    def wostore_cloud_receive_sign_reward(self, cloud_token, name, order_id):
        payload = {"accesstoken": cloud_token, "activityOrderid": order_id, "account": "", "accountType": ""}
        res = self.session.post(
            "https://h5forphone.wostore.cn/h5forphone/activity/raffleSignIn",
            data=json.dumps(payload),
            headers=self.wostore_cloud_h5_headers(cloud_token),
            timeout=WOSTORE_CLOUD_TIMEOUT,
        ).json()
        self.log(f"沃云手机: 领取{name}：{res.get('msg', '未知')}", notify=True)
        return res

    def wostore_cloud_activity_login(self, cloud_token, activity_code, login_activity_id=None, channel_id=None):
        payload = {"identityType": "cloudPhoneLogin", "code": cloud_token,
                   "activityId": login_activity_id or WOSTORE_CLOUD_LOGIN_ACTIVITY_ID, "device": "device"}
        if channel_id:
            payload['channelId'] = channel_id
        res = self.wostore_cloud_activity_post(
            "/h5api/activity-service/user/login",
            payload,
            "",
            "获取云任务token",
        )
        token = (res.get("data") or {}).get("user_token") or ""
        if token:
            self.log("沃云手机: 云任务Token获取成功")
        else:
            self.log(f"沃云手机: 云任务Token获取失败 - {res.get('msg') or pretty_json(res)}")
        return token

    def wostore_cloud_points_sign(self, user_token, sign_code):
        if not sign_code:
            return {}
        res = self.wostore_cloud_activity_post(
            "/h5api/activity-service/points/v1/sign",
            {"activityCode": sign_code},
            user_token,
            "积分签到",
        )
        self.log(f"沃云手机: 积分签到：{res.get('msg', '未知')}", notify=True)
        return res

    def wostore_cloud_task_list(self, user_token, activity_code):
        res = self.wostore_cloud_activity_post(
            "/h5api/activity-service/user/task/list",
            {"activityCode": activity_code},
            user_token,
            "查询任务列表",
        )
        data = res.get("data") or {}
        task_list = data.get("taskList") or data.get("list") or data.get("tasks") or res.get("taskList") or []
        self.log(f"沃云手机: 活动[{activity_code}]查询到 {len(task_list)} 个任务")
        if not task_list:
            self.log(f"沃云手机: 活动[{activity_code}]无可执行任务 - {response_summary(res)}")
            return res
        done = 0
        pending = {}
        daily_limit = False
        for task in task_list:
            name = task.get("taskName", "未知任务")
            code = task.get("taskCode", "")
            status = str(task.get("status") or task.get("taskStatus") or task.get("state") or "").upper()
            if status in {"OBTAINED", "RECEIVED", "FINISHED", "DONE"}:
                done += 1
                self.log(f"沃云手机: 已完成[{name}]")
            elif status in {"UNCLAIMED", "CLAIMABLE", "COMPLETED", "FINISH"}:
                self.log(f"沃云手机: 领取[{name}]奖励")
                result = self.wostore_cloud_receive_task(user_token, activity_code, code)
                if "每日限完成一个此类任务" in str(result.get("msg", "")):
                    self.log("沃云手机: 已达当日任务上限，停止本活动")
                    daily_limit = True
                    break
            elif status == "INCOMPLETE":
                self.log(f"沃云手机: 执行[{name}] 状态 {status or '未知'}")
                result = self.wostore_cloud_finish_task(user_token, activity_code, task)
                if str(result.get('code')) == '20402':
                    pending[code] = name
                if "每日限完成一个此类任务" in str(result.get("msg", "")):
                    self.log("沃云手机: 已达当日任务上限，停止本活动")
                    daily_limit = True
                    break
            else:
                self.log(f"沃云手机: 跳过[{name}] 未知状态 {status or '空'}")
        self.log(f"沃云手机: 活动[{activity_code}]执行前已完成 {done}/{len(task_list)} 个任务")
        if pending and not daily_limit:
            self.log(f'沃云手机: {len(pending)} 个任务等待服务端进度，稍后补查一次')
            time.sleep(15)
            refreshed = self.wostore_cloud_activity_post(
                '/h5api/activity-service/user/task/list', {'activityCode': activity_code}, user_token, '补查任务进度')
            detail = refreshed.get('data') or {}
            current = detail.get('taskList') or detail.get('list') or detail.get('tasks') or refreshed.get('taskList') or []
            for task in current:
                code = task.get('taskCode', '')
                status = str(task.get('status') or task.get('taskStatus') or task.get('state') or '').upper()
                if code not in pending or status not in {'UNCLAIMED', 'CLAIMABLE', 'COMPLETED', 'FINISH'}:
                    continue
                self.log(f'沃云手机: 补领[{pending[code]}]奖励')
                result = self.wostore_cloud_receive_task(user_token, activity_code, code)
                if '每日限完成一个此类任务' in str(result.get('msg', '')):
                    self.log('沃云手机: 已达当日任务上限，停止补领')
                    break
        return res

    def wostore_cloud_finish_task(self, user_token, activity_code, task):
        task_code = task.get("taskCode", "")
        task_name = task.get("taskName") or task.get("taskDesc") or task_code
        res = self.wostore_cloud_activity_post(
            "/h5api/activity-service/user/task/logs",
            {
                "logType": "01",
                "logCode": task_code,
                "logSource": "01",
                "logDetail": task_name,
            },
            user_token,
            "完成任务",
        )
        self.log(f"沃云手机: 任务状态：{res.get('msg', '未知')}")
        if str(res.get("code")) != "200":
            self.log(f"沃云手机: 任务[{task_name}]完成失败，跳过领取")
            return res
        time.sleep(15)
        return self.wostore_cloud_receive_task(user_token, activity_code, task_code)

    def wostore_cloud_receive_task(self, user_token, activity_code, task_code):
        res = self.wostore_cloud_activity_post(
            "/h5api/activity-service/user/task/raffle/get",
            {"activityCode": activity_code, "taskCode": task_code},
            user_token,
            "领取任务奖励",
        )
        self.log(f"沃云手机: 奖励领取结果：{res.get('msg', '未知')}", notify=True)
        return res

    def wostore_cloud_lottery_count(self, user_token, activity_code):
        res = self.wostore_cloud_activity_post(
            "/h5api/activity-service/user/task/list",
            {"activityCode": activity_code},
            user_token,
            "查询抽奖次数",
        )
        data = res.get("data") or {}
        count = int(data.get("rafflesLeftCount") or data.get("raffleLeftCount") or data.get("lotteryLeftCount") or res.get("rafflesLeftCount") or res.get("raffleLeftCount") or 0)
        self.log(f"沃云手机: 活动[{activity_code}]剩余抽奖次数：{count}")
        return count

    def wostore_cloud_draw(self, user_token, activity_code):
        res = self.wostore_cloud_activity_post(
            "/h5api/activity-service/lottery",
            {"activityCode": activity_code},
            user_token,
            "抽奖",
        )
        prize = (res.get("data") or {}).get("prizeName") or res.get("msg") or "未知奖励"
        self.log(f"沃云手机: 抽奖获得：{prize}", notify=True)
        return res

    def wostore_points_history_has_prize(self, user_token, goods_id):
        try:
            res = self.session.get(
                f"https://uphone.wostore.cn/h5api/activity-service/points/v1/lottery/history?page=1&pageSize=20&goodsId={goods_id}",
                headers=self.wostore_cloud_activity_headers(user_token),
                timeout=WOSTORE_CLOUD_TIMEOUT,
            ).json()
            if res.get('code') != 200:
                return False
            dates = (datetime.now().strftime('%Y-%m-%d'), (datetime.now() - timedelta(days=1)).strftime('%Y-%m-%d'))
            data = res.get("data") or {}
            records = data if isinstance(data, list) else data.get("records", []) or data.get("list", [])
            for item in records:
                prize = str(item.get('prize_name') or item.get('prizeName') or '')
                if str(item.get("createTime") or item.get("drawTime") or "").startswith(dates) and WOSTORE_POINTS_STOP_PRIZE in prize and item.get('is_drawn', 1) == 0:
                    return True
        except Exception as e:
            self.log(f"沃云手机: 积分抽奖记录查询异常 {e}")
        return False

    def wostore_points_exchange_remain(self, user_token, goods_id):
        try:
            res = self.session.get(
                f"https://uphone.wostore.cn/h5api/activity-service/points/v1/exchange/list?activityCode={WOSTORE_POINTS_ACT_CODE}",
                headers=self.wostore_cloud_activity_headers(user_token),
                timeout=WOSTORE_CLOUD_TIMEOUT,
            ).json()
            data = res.get("data") or {}
            goods_list = data if isinstance(data, list) else data.get("goodsList", []) or data.get("list", [])
            for item in goods_list:
                if str(item.get("goodsId")) == str(goods_id):
                    remain = safe_int(item.get("remainUser") or item.get("remainCount") or item.get("surplusCount"), 0)
                    self.log(f"沃云手机: 积分商品[{goods_id}]剩余次数：{remain}")
                    return remain
        except Exception as e:
            self.log(f"沃云手机: 积分兑换列表查询异常 {e}")
        return 0

    def wostore_points_lottery(self, user_token, goods_id):
        res = self.wostore_cloud_activity_post(
            "/h5api/activity-service/points/v1/lottery",
            {"activityCode": WOSTORE_POINTS_ACT_CODE, "goodsId": goods_id},
            user_token,
            "积分抽奖",
        )
        results = (res.get("data") or {}).get("results") or []
        if not results and res.get("data"):
            results = [res.get("data")]
        prizes = [str(item.get("prizeName") or "未知") for item in results]
        label = "积分单抽" if str(goods_id) == str(WOSTORE_POINTS_GOODS_ID_1) else "积分10连抽"
        self.log(f"沃云手机: {label}：{res.get('msg') or '、'.join(prizes) or '未知'}", notify=True)
        return any(item.get('isDrawn') and WOSTORE_POINTS_STOP_PRIZE in str(item.get('prizeName', '')) for item in results)

    def wostore_cloud_device_status(self, cloud_token):
        res = self.wostore_cloud_bucp_get("/servers/resource/instance/list?pageNum=1&pageSize=200", cloud_token)
        rows = res.get("rows") or (res.get("data") or {}).get("rows") or []
        for device in rows:
            device_id = device.get("id") or device.get("deviceId") or ""
            status = device.get("status", "?")
            if status == "running":
                self.log("沃云手机: 设备运行正常")
            elif status == "pre_create":
                self.wostore_cloud_device_action(cloud_token, "/servers/resource/instance/cpInstanceAction", {"action": "allot", "cpInstanceId": device_id}, "激活设备")
            elif status == 'ready':
                headers = self.wostore_cloud_headers(cloud_token)
                headers.update({'Host': 'uphone.wo-adv.cn', 'channel': 'ST-Wode',
                                'X-Tingyun': 'c=A|uBuVhVARE0A', 'source': '4', 'os': 'H5'})
                synced = self.session.get('https://uphone.wo-adv.cn/bucp/servers/resource/instance/syncStatus',
                    params={'cpInstanceId': device_id}, headers=headers, timeout=WOSTORE_CLOUD_TIMEOUT).json()
                self.log(f"沃云手机: 同步设备状态 {synced.get('msg', '')}")
            else:
                self.wostore_cloud_device_action(cloud_token, "/servers/resource/backup/recover", {"cpInstanceId": device_id}, "恢复设备")
        return res

    def wostore_cloud_device_action(self, cloud_token, path, payload, label):
        res = self.wostore_cloud_bucp_post(path, cloud_token, payload)
        self.log(f"沃云手机: {label}结果：{res.get('msg', '未知')}")
        return res

    def wostore_refresh_activity_config(self):
        global WOSTORE_CLOUD_SIGN_CODE, WOSTORE_CLOUD_ACTIVITY_CODES
        global WOSTORE_CLOUD_LOGIN_ACTIVITY_ID, WOSTORE_LOTTERY_ACTIVITY_CODES
        if getattr(UserService, '_wostore_config_loaded', False):
            return
        UserService._wostore_config_loaded = True
        try:
            with requests.Session() as source:
                data = FailoverSession(source, self).get('https://gitee.com/kele2233/genxin/raw/master/ydid.json', timeout=10).json()
            def activity(key):
                value = data.get(key, '')
                return value if isinstance(value, str) and re.fullmatch(r'[A-Za-z0-9_-]{1,80}', value) else ''
            if not os.getenv('UNICOM_WOSTORE_SIGN_CODE') and activity('new_sign_code'):
                WOSTORE_CLOUD_SIGN_CODE = activity('new_sign_code')
            if not os.getenv('UNICOM_WOSTORE_ACTIVITY_CODES') and not os.getenv('UNICOM_WOSTORE_ACTIVITY_CODE') and activity('new_activity_code'):
                WOSTORE_CLOUD_ACTIVITY_CODES = [activity('new_activity_code')]
            if not os.getenv('UNICOM_WOSTORE_LOGIN_ACTIVITY_ID') and activity('activityCode'):
                WOSTORE_CLOUD_LOGIN_ACTIVITY_ID = activity('activityCode')
            if not os.getenv('UNICOM_WOSTORE_LOTTERY_ACTIVITY_CODES'):
                codes = [activity(key) for key in ('activityCode', 'activityCode2') if activity(key)]
                if codes:
                    WOSTORE_LOTTERY_ACTIVITY_CODES = list(dict.fromkeys(codes))
        except Exception as e:
            self.log(f'沃云手机: 活动配置更新失败 {type(e).__name__}，使用本地配置')

    def wostore_cloud_task(self, is_query_only=False):
        self.log("==== 沃云手机 ====")
        if is_query_only:
             self.log("沃云手机: [查询模式] 此平台暂无资产或余额可供查询", notify=True)
             return
        self.wostore_refresh_activity_config()
        ticket = self.wostore_cloud_get_ticket()
        if not ticket:
             self.log("沃云手机: 获取入口 Ticket 失败 (为空)")
             return
        tokens = self.wostore_cloud_login(ticket)
        if not tokens:
            self.log("沃云手机: 登录失败，跳过后续任务")
            return
        cloud_token = tokens["cloud_token"]
        self.wostore_cloud_user_info(cloud_token)
        self.wostore_cloud_sign(cloud_token)
        time.sleep(3)
        self.wostore_cloud_sign_rewards(cloud_token)
        points_user_token = ""
        for activity_code in WOSTORE_CLOUD_ACTIVITY_CODES:
            user_token = self.wostore_cloud_activity_login(cloud_token, activity_code)
            if not user_token:
                continue
            if not points_user_token:
                points_user_token = user_token
            self.wostore_cloud_points_sign(user_token, WOSTORE_CLOUD_SIGN_CODE)
            self.wostore_cloud_task_list(user_token, activity_code)
        # 抽奖: 使用抽奖专用活动码 (先做该活动专属任务, 再查次数抽奖)
        nba_code = 'HD2026101300381'
        for lottery_code in dict.fromkeys(WOSTORE_LOTTERY_ACTIVITY_CODES + [nba_code]):
            lottery_token = self.wostore_cloud_activity_login(cloud_token, lottery_code, login_activity_id=lottery_code,
                                                             channel_id='banner' if lottery_code == nba_code else None)
            if not lottery_token:
                continue
            self.wostore_cloud_task_list(lottery_token, lottery_code)
            for _ in range(self.wostore_cloud_lottery_count(lottery_token, lottery_code)):
                self.wostore_cloud_draw(lottery_token, lottery_code)
                time.sleep(3)
        if points_user_token:
            if self.wostore_points_history_has_prize(points_user_token, WOSTORE_POINTS_GOODS_ID_1):
                self.log("沃云手机: 今日已中奖，跳过积分单抽")
            else:
                for _ in range(min(self.wostore_points_exchange_remain(points_user_token, WOSTORE_POINTS_GOODS_ID_1), WOSTORE_POINTS_MAX_DRAW)):
                    if self.wostore_points_lottery(points_user_token, WOSTORE_POINTS_GOODS_ID_1):
                        break
                    time.sleep(3)
            for _ in range(min(self.wostore_points_exchange_remain(points_user_token, WOSTORE_POINTS_GOODS_ID_10), WOSTORE_POINTS_MAX_DRAW)):
                self.wostore_points_lottery(points_user_token, WOSTORE_POINTS_GOODS_ID_10)
                time.sleep(3)
        self.wostore_cloud_point_info(cloud_token)
        self.wostore_cloud_device_status(cloud_token)

    def regional_task(self, is_query_only=False):
        """区域专区任务入口"""
        is_xinjiang = False
        is_henan = False
        is_yunnan = False
        is_liaoning = False
        is_anhui = False
        if hasattr(self, 'city_info') and self.city_info and isinstance(self.city_info, list):
            try:
                for city in self.city_info:
                    pro_name = city.get('proName', '')
                    if "新疆" in pro_name: is_xinjiang = True
                    if "河南" in pro_name: is_henan = True
                    if "云南" in pro_name: is_yunnan = True
                    if "辽宁" in pro_name: is_liaoning = True
                    if "安徽" in pro_name: is_anhui = True
            except: pass
        rc = globalConfig.get("regional_config", {})
        if is_query_only:
            self.log("==== 区域专区 (查询模式) ====")
            if is_xinjiang:
                self.log("新疆专区: [查询模式] 跳过每日打卡，尝试查询每月抽奖记录")
                try:
                    ticket_res = self.openPlatLineNew("https://zy100.xj169.com/touchpoint/openapi/jumpHandRoom1G?source=155&type=02")
                    if ticket_res and ticket_res.get("ticket"):
                        token = self.xj_get_token(ticket_res.get("ticket"))
                        if token:
                            self.xj_query_monthly_draw_records(token)
                except Exception as e:
                    self.log(f"新疆专区: [查询模式] 查询每月抽奖记录异常 {e}")
            if is_henan:
                is_signed = self.shangdu_get_sign_status()
                if is_signed is True:
                    self.log("河南商都: [状态查询] 今日已签到")
                elif is_signed is False:
                    self.log("河南商都: [状态查询] 今日未签到")
                else:
                    self.log("河南商都: [状态查询] 查询失败")
            if is_yunnan:
                self.yunnan_life_task(is_query_only=True)
            if is_liaoning:
                self.ln_flmf_task(is_query_only=True)
            if is_anhui and AH_FRIDAY_AMOUNT:
                self.log(f"安徽超级星期五: [查询模式] 目标面额{AH_FRIDAY_AMOUNT}元 (仅周五10点执行)")
            return
        if is_xinjiang:
            self.log("==== 新疆专区 ====")
            self.xj_task_main()
        if is_henan:
            self.log("==== 河南商都 ====")
            self.shangdu_task_main()
        if is_yunnan:
            self.log("==== 云南生活 ====")
            self.yunnan_life_task()
        if is_liaoning:
            self.log("==== 辽宁福利魔方 ====")
            self.ln_flmf_task()
        if is_anhui and AH_FRIDAY_AMOUNT and rc.get("run_ah_friday", True):
            self.log("==== 安徽超级星期五 ====")
            self.ah_friday_task()

    def yunnan_life_base_headers(self, token=None, extra=None):
        headers = {
            "Referer": "https://wsm.wx.yn10010.com/",
            "Sec-Fetch-Dest": "empty",
            "Sec-Fetch-Mode": "cors",
            "Sec-Fetch-Site": "same-origin",
            "Content-Type": "application/json;charset=UTF-8",
            "Accept-Language": "zh-CN,en-US;q=0.8",
            "User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 16_6 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/15E148 unicom{version:iphone_c@12.1001};ltst;OSVersion/16.6",
        }
        if token:
            headers["token"] = token
        if extra:
            headers.update(extra)
        return headers

    def yunnan_life_calc_sign(self, payload):
        parts = []
        for key in sorted(payload.keys()):
            value = payload[key]
            if isinstance(value, dict):
                encoded = quote(json.dumps(value, ensure_ascii=False, separators=(',', ':')), safe="")
            else:
                encoded = quote(str(value), safe="")
            parts.append(f"{key}={encoded}")
        raw = "&".join(parts).lower() + YUNNAN_LIFE_SIGN_SALT
        return hashlib.md5(hashlib.md5(raw.encode('utf-8')).hexdigest().encode('utf-8')).hexdigest()

    def yunnan_life_signed_headers(self, token, payload):
        return self.yunnan_life_base_headers(token, {
            "Origin": YUNNAN_LIFE_BASE_URL,
            "accessKeyId": YUNNAN_LIFE_ACCESS_KEY,
            "time": str(round(time.time() * 1000)),
            "sign": self.yunnan_life_calc_sign(payload),
        })

    def yunnan_life_get_ticket(self):
        if not self.ecs_token:
            return None
        try:
            res = self.session.get(
                "https://m.client.10010.com/mobileService/openPlatform/openPlatLineNew.htm",
                params={
                    "to_url": YUNNAN_LIFE_TO_URL,
                    "amp;s": "100000425",
                    "amp;boothCode": "YN-QCQYCS245",
                    "amp;boothAccessMode": "24",
                },
                headers={
                    "Cookie": f"ecs_token={self.ecs_token}",
                    "Referer": "https://wsm.wx.yn10010.com/",
                    "Accept-Language": "zh-CN,zh-Hans;q=0.9",
                    "Sec-Fetch-Mode": "navigate",
                    "Sec-Fetch-Dest": "document",
                    "Sec-Fetch-Site": "cross-site",
                    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                    "User-Agent": self.yunnan_life_base_headers().get("User-Agent"),
                },
                allow_redirects=False,
                timeout=15,
            )
            location = res.headers.get("Location", "")
            match = re.search(r'ticket=([^&]+)', location)
            return match.group(1) if match else None
        except Exception as e:
            self.log(f"云南生活: 获取 ticket 异常: {e}")
            return None

    def yunnan_life_get_token(self, ticket):
        if not ticket:
            return None
        try:
            resp = self.session.get(
                f"{YUNNAN_LIFE_BASE_URL}/2b2c-mobile/getPhoneNumber",
                params={"ticket": ticket},
                headers=self.yunnan_life_base_headers(extra={"Content-Type": "application/json;charset=gb2312"}),
                timeout=15,
            )
            token = resp.headers.get("token") or resp.headers.get("Token")
            if not token:
                try:
                    data = resp.json()
                except Exception:
                    data = {}
                token = data.get("token") or data.get("data", {}).get("token")
            if not token:
                self.log(f"云南生活: 未找到 token，响应: {resp.text[:160]}")
                return None
            return token if str(token).startswith("Bearer ") else f"Bearer {token}"
        except Exception as e:
            self.log(f"云南生活: 获取 token 异常: {e}")
            return None

    def yunnan_life_login(self):
        ticket = self.yunnan_life_get_ticket()
        if not ticket:
            self.log("云南生活: 获取 ticket 失败")
            return None
        token = self.yunnan_life_get_token(ticket)
        if not token:
            self.log("云南生活: 获取 token 失败")
            return None
        return token

    def yunnan_life_do_task(self, token, payload):
        task_name = payload.get("taskName", payload.get("taskCode", "未知任务"))
        try:
            res = self.session.post(
                f"{YUNNAN_LIFE_BASE_URL}/2b2c-mobile/activity/task/addTaskUser",
                data=json.dumps(payload, ensure_ascii=False, separators=(',', ':')),
                headers=self.yunnan_life_signed_headers(token, payload),
                timeout=15,
            ).json()
            if res.get("resultCode") == "0000":
                self.log(f"云南生活: ✅ {task_name}")
            else:
                self.log(f"云南生活: ❌ {task_name}: {res.get('resultMsg', '')}")
        except Exception as e:
            self.log(f"云南生活: [{task_name}] 异常: {e}")

    def yunnan_life_do_lottery(self, token, times=2):
        payload = {"actId": YUNNAN_LIFE_ACT_ID, "boothCode": ""}
        headers = self.yunnan_life_base_headers(token, {"Origin": YUNNAN_LIFE_BASE_URL})
        for i in range(times):
            try:
                res = self.session.post(
                    f"{YUNNAN_LIFE_BASE_URL}/2b2c-mobile/acttmpl/lottery/actLuckyDrawy",
                    data=json.dumps(payload, ensure_ascii=False, separators=(',', ':')),
                    headers=headers,
                    timeout=15,
                ).json()
                if res.get("resultCode") == "0000":
                    self.log(f"云南生活: ✅ 第{i + 1}次抽奖请求成功")
                else:
                    self.log(f"云南生活: ❌ 第{i + 1}次抽奖失败: {res.get('resultMsg', '')}")
            except Exception as e:
                self.log(f"云南生活: 第{i + 1}次抽奖异常: {e}")
            if i < times - 1:
                time.sleep(2)

    def yunnan_life_get_lottery_results(self, token):
        try:
            resp = self.session.get(
                f"{YUNNAN_LIFE_BASE_URL}/2b2c-mobile/acttmpl/lottery/getUserRecordListActInfo",
                params={"actId": YUNNAN_LIFE_ACT_ID, "periodId": YUNNAN_LIFE_ACT_ID},
                headers=self.yunnan_life_base_headers(token, {"Content-Type": "application/json;charset=gb2312"}),
                timeout=15,
            )
            data = resp.json()
            today = datetime.now().strftime("%Y-%m-%d")
            awards = []
            for item in data.get("data", {}).get("recordList", []):
                if str(item.get("createTime", "")).startswith(today):
                    awards.append(item.get("awardName", "未知"))
            if awards:
                for award in awards:
                    self.log(f"云南生活: 🎁 抽奖结果 - {award}", notify=True)
            else:
                self.log("云南生活: 今日暂无抽奖记录")
        except Exception as e:
            self.log(f"云南生活: 查询抽奖结果异常: {e}")

    def yunnan_life_get_bean_balance(self, token):
        try:
            payload = {}
            res = self.session.post(
                f"{YUNNAN_LIFE_BASE_URL}/user/beans/api/getTotalAvailableBeansByPhone",
                data=json.dumps(payload, ensure_ascii=False, separators=(',', ':')),
                headers=self.yunnan_life_signed_headers(token, payload),
                timeout=15,
            ).json()
            if res.get("resultCode") == "0000":
                self.log(f"云南生活: 💰 当前云豆余额: {res.get('data', 0)}", notify=True)
            else:
                self.log(f"云南生活: 获取云豆失败: {res.get('resultMsg', '')}")
        except Exception as e:
            self.log(f"云南生活: 查询云豆异常: {e}")

    def yunnan_life_task(self, is_query_only=False):
        token = self.yunnan_life_login()
        if not token:
            return
        if is_query_only:
            self.log("云南生活: [查询模式] 查询云豆余额")
            self.yunnan_life_get_bean_balance(token)
            return
        for task in YUNNAN_LIFE_TASKS:
            self.yunnan_life_do_task(token, task)
            time.sleep(2)
        self.yunnan_life_do_lottery(token, times=2)
        self.yunnan_life_get_lottery_results(token)
        self.yunnan_life_get_bean_balance(token)

    def xj_task_main(self):
        ticket_res = self.openPlatLineNew("https://zy100.xj169.com/touchpoint/openapi/jumpHandRoom1G?source=155&type=02")
        if not ticket_res or not ticket_res.get("ticket"):
            self.log("新疆专区: 获取入口 ticket 失败")
            return
        token = self.xj_get_token(ticket_res.get("ticket"))
        if token:
            self.xj_do_draw(token, "Jan2026Act")
            day = datetime.now().day
            if 19 <= day <= 25:
                self.xj_usersday_task(token)
            self.xj_monthly_draw_task(token)

    def xj_get_token(self, ticket):
        try:
            url = "https://zy100.xj169.com/touchpoint/openapi/getTokenAndCity"
            if isinstance(ticket, dict):
                ticket = ticket.get("ticket")
            data = {"ticket": ticket}
            headers = {
                "Referer": f"https://zy100.xj169.com/touchpoint/openapi/jumpHandRoom1G?source=155&type=02&ticket={ticket}",
                "User-Agent": XJ_USER_AGENT,
            }
            res = self.session.post(url, data=data, headers=headers).json()
            result = res.get('result', {})
            if result.get('code') == 0 and result.get('data', {}).get('token'):
                return result.get('data', {}).get('token')
            token = res.get("data", {}).get("token")
            if token:
                return token
            return None
        except Exception as e:
            self.log(f"新疆专区: 获取 token 异常 {e}")
            return None

    def xj_do_draw(self, token, act_id):
        try:
            url = f"https://zy100.xj169.com/touchpoint/openapi/marchAct/draw_{act_id}"
            data = {"activityId": f"daka{act_id}", "prizeId": ""}
            headers = {"userToken": token, "User-Agent": XJ_USER_AGENT}
            res = self.session.post(url, data=data, headers=headers).json()
            msg = res.get('result', {}).get('msg') or res.get('result', {}).get('data') or "失败"
            self.log(f"新疆专区: 每日打卡 - {msg}", notify=True)
        except Exception as e:
            self.log(f"新疆专区: 打卡异常 {e}")

    def xj_usersday_task(self, token):
        try:
            url = "https://zy100.xj169.com/touchpoint/openapi/marchAct/draw_UsersDay2025Act"
            data = {"activityId": "usersDay2025Act", "prizeId": "hfq_twenty"}
            headers = {"userToken": token, "User-Agent": XJ_USER_AGENT}
            res = self.session.post(url, data=data, headers=headers).json()
            msg = res.get('result', {}).get('msg') or res.get('result', {}).get('data') or "失败"
            self.log(f"新疆客户日: 秒杀结果 - {msg}", notify=True)
        except Exception as e:
            self.log(f"新疆客户日: 秒杀异常 {e}")

    def xj_monthly_draw_once(self, token):
        headers = {
            "User-Agent": XJ_USER_AGENT,
            "userToken": token,
            "Content-Type": "application/x-www-form-urlencoded;charset=UTF-8",
        }
        payload = {"activityId": XJ_ACTIVITY_ID, "prizeId": "", "commHighFlag": "false"}
        try:
            res = self.session.post(
                f"https://zy100.xj169.com/touchpoint/openapi/themeAct/draw_{XJ_ACTIVITY_ID}",
                data=payload,
                headers=headers,
                timeout=10,
            ).json()
            code = res.get("code")
            msg = str(res.get("msg", ""))
            msg_type = str(res.get("msgType", ""))
            data = res.get("data", "")
            if code == "ERROR":
                data_str = str(data)
                if "已用完" in data_str or "已抽完" in data_str or msg_type == "101":
                    return "done", f"今日机会已用尽 ({data_str or msg or '无可用次数'})"
                if "频率过高" in msg:
                    return "done", "接口频率限制"
                if "缺少参数" in msg:
                    return "invalid", "token 已失效"
                return "done", f"抽奖失败: {data_str or msg or '未知错误'}"
            if code == "SUCCESS":
                if msg == "thanks1":
                    return "continue", f"未中奖 ({data or msg})"
                return "won", f"中奖: {data or '未知奖品'}"
            if str(code) == "401":
                return "invalid", "token 已失效"
            return "continue", f"未中奖 ({msg or data or code})"
        except Exception as e:
            return "error", f"请求异常: {e}"

    def xj_query_monthly_draw_records(self, token):
        headers = {
            "User-Agent": XJ_USER_AGENT,
            "userToken": token,
            "Content-Type": "application/x-www-form-urlencoded;charset=UTF-8",
        }
        try:
            res = self.session.post(
                "https://zy100.xj169.com/touchpoint/openapi/drawAct/getPrizesScroll",
                data={"activityId": XJ_ACTIVITY_ID},
                headers=headers,
                timeout=10,
            ).json()
            data = res.get("data", [])
            if not data:
                self.log("新疆专区: 每月抽奖暂无中奖记录")
                return
            if isinstance(data, dict):
                data = [data]
            if isinstance(data, list) and data and isinstance(data[0], str):
                for item in data[:5]:
                    self.log(f"新疆专区: 每月抽奖记录 - {item}", notify=True)
                return
            displayed = 0
            for item in data:
                if not isinstance(item, dict):
                    continue
                prize_name = item.get("prizeName") or item.get("prizeId") or "未知奖品"
                draw_ts = safe_int(item.get("drawDate"), 0)
                draw_date = datetime.fromtimestamp(draw_ts / 1000).strftime("%m-%d") if draw_ts else "未知时间"
                self.log(f"新疆专区: 每月抽奖记录 - {prize_name} ({draw_date})", notify=True)
                displayed += 1
                if displayed >= 5:
                    break
            if displayed == 0:
                self.log("新疆专区: 每月抽奖暂无可展示记录")
        except Exception as e:
            self.log(f"新疆专区: 查询每月抽奖记录异常 {e}")

    def xj_monthly_draw_task(self, token):
        self.log(f"新疆专区: 每月抽奖活动 {XJ_ACTIVITY_ID}")
        for i in range(XJ_MONTHLY_DRAW_ATTEMPT_COUNT):
            status, msg = self.xj_monthly_draw_once(token)
            self.log(
                f"新疆专区: 每月抽奖第{i + 1}次 - {msg}",
                notify=status == "won",
            )
            if status in {"done", "won", "invalid"}:
                break
            time.sleep(random.uniform(1, 2))
        self.xj_query_monthly_draw_records(token)

    def shangdu_get_sign_status(self):
        try:
            url = "https://app.shangdu.com/monthlyBenefit/v1/signIn/queryCumulativeSignAxis"
            headers = {
                "Origin": "https://app.shangdu.com",
                "Referer": "https://app.shangdu.com/monthlyBenefit/index.html",
                "edop_flag": "0", "Content-Type": "application/json"
            }
            res = self.session.post(url, json={}, headers=headers).json()
            if res.get('result', {}).get('code') == "0000":
                return res.get('result', {}).get('data', {}).get('todaySignFlag') == "1"
            return None
        except: return None

    def shangdu_sign_retry(self):
        try:
            url = "https://app.shangdu.com/monthlyBenefit/v1/signIn/userSignIn"
            headers = {
                "Origin": "https://app.shangdu.com",
                "Referer": "https://app.shangdu.com/monthlyBenefit/index.html",
                "edop_flag": "0", "X-Requested-With": "XMLHttpRequest",
                "Content-Type": "application/json"
            }
            res = self.session.post(url, json={}, headers=headers).json()
            code = res.get('result', {}).get('code')
            data = res.get('result', {}).get('data', {})
            if code == "0000":
                prize = data.get('prizeResp', {}).get('prizeName')
                if prize: self.log(f"河南商都: 签到成功(重试) - 获得 {prize}", notify=True)
                else: self.log("河南商都: 签到成功(重试)")
            elif code == "0019":
                self.log("河南商都: 重试仍返回重复签到")
            else:
                self.log(f"河南商都: A签到重试失败 - {res.get('result', {}).get('msg')}")
        except Exception as e:
            self.log(f"河南商都: 签到重试异常 {e}")

    def shangdu_task_main(self):
        if not self.ecs_token: return
        url = f"https://m.client.10010.com/edop_ng/getTicketByNative?appId=edop_unicom_4b80047a&token={self.ecs_token}"
        res = self.session.get(url).json()
        ticket = res.get('result', {}).get('ticket')
        if not ticket:
            self.log("河南商都: 获取Ticket失败")
            return
        login_url = f"https://app.shangdu.com/monthlyBenefit/v1/common/config?ticket={ticket}"
        headers_login = {
             "Origin": "https://app.shangdu.com",
             "Referer": "https://app.shangdu.com/monthlyBenefit/index.html",
             "edop_flag": "0", "Accept": "application/json, text/plain, */*"
        }
        self.session.get(login_url, headers=headers_login)
        time.sleep(1.5)
        sign_url = "https://app.shangdu.com/monthlyBenefit/v1/signIn/userSignIn"
        headers_sign = {
             "Origin": "https://app.shangdu.com",
             "Referer": "https://app.shangdu.com/monthlyBenefit/index.html",
             "edop_flag": "0", "X-Requested-With": "XMLHttpRequest",
             "Content-Type": "application/json"
        }
        res_sign = self.session.post(sign_url, json={}, headers=headers_sign).json()
        code = res_sign.get('result', {}).get('code')
        data = res_sign.get('result', {}).get('data', {})
        if code == "0000":
             if data.get('value') == "0001":
                 self.log("河南商都: 签到失败 - Cookie无效")
             else:
                 prize = data.get('prizeResp', {}).get('prizeName', '已签到')
                 self.log(f"河南商都: 签到结果 - {prize}", notify=True)
        elif code == "0019":
             time.sleep(1)
             is_signed = self.shangdu_get_sign_status()
             if is_signed is True:
                 self.log("河南商都: 今日已签到")
             elif is_signed is False:
                 self.log("河南商都: 状态未签到但返回重复，尝试重试...")
                 time.sleep(2)
                 self.shangdu_sign_retry()
             else:
                 self.log("河南商都: 今日已签到 (状态未知)")
        else:
             self.log(f"河南商都: 签到失败 - {code} : {res_sign.get('result', {}).get('msg')}")

    def ln_flmf_get_sid(self):
        """辽宁福利魔方: 通过 openPlatLineNew → autoLogin 获取 sid"""
        try:
            ticket_res = self.openPlatLineNew("https://weixin.linktech.hk/lv-web/handHall/autoLogin?actcode=sign")
            if not ticket_res or not ticket_res.get('ticket'):
                self.log("辽宁福利魔方: 获取ticket失败")
                return None
            ticket = ticket_res['ticket']
            type_val = ticket_res.get('type', '06')
            mobile = getattr(self, 'account_mobile', getattr(self, 'mobile', ''))
            timestamp = datetime.now().strftime('%Y%m%d%H%M%S')
            postage = hashlib.md5(f"{mobile}{timestamp}".encode()).hexdigest()
            login_url = "https://weixin.linktech.hk/lv-web/handHall/autoLogin"
            params = {
                "actcode": "sign",
                "type": type_val,
                "ticket": ticket,
                "version": COMMON_CONSTANTS["APP_VERSION"],
                "timestamp": timestamp,
                "desmobile": mobile,
                "num": "0",
                "postage": postage,
                "userNumber": mobile
            }
            res = self.session.get(login_url, params=params, allow_redirects=False, timeout=15)
            if res.status_code != 302 or 'Location' not in res.headers:
                self.log(f"辽宁福利魔方: autoLogin期望302, 实际{res.status_code}")
                return None
            loc = res.headers['Location']
            sid_match = re.search(r'sid[=%]3[Dd]?([a-f0-9]{32})', loc)
            if not sid_match:
                parsed = urlparse(unquote(loc))
                qs = parse_qs(parsed.query)
                params_val = qs.get('params', [''])[0]
                if 'sid=' in params_val:
                    inner_qs = parse_qs(params_val)
                    sid = inner_qs.get('sid', [''])[0]
                else:
                    sid = qs.get('sid', [''])[0]
            else:
                sid = sid_match.group(1)
            if sid and len(sid) == 32:
                self.log(f"辽宁福利魔方: 获取sid成功 ({sid[:8]}...)")
                return sid
            self.log(f"辽宁福利魔方: 重定向中未找到sid")
        except Exception as e:
            self.log(f"辽宁福利魔方: 获取sid异常 - {e}")
        return None

    def ln_flmf_api(self, sid, endpoint, extra_data=None):
        """辽宁福利魔方: 通用API调用"""
        url = f"https://weixin.linktech.hk/lv-apiaccess/welfareCenter/{endpoint}"
        headers = {
            "Content-Type": "application/x-www-form-urlencoded",
            "Origin": "https://weixin.linktech.hk",
            "Referer": f"https://weixin.linktech.hk/app/flmf/LV-202111-04/moreShatter?sid={sid}&actcode=welfareCenter",
            "User-Agent": "Mozilla/5.0 (Linux; Android 10; MI 8) AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 Chrome/143.0.7499.146 Mobile Safari/537.36; unicom{version:android@11.0802}"
        }
        data = f"sid={sid}&actcode=welfareCenter"
        if extra_data:
            data += f"&{extra_data}"
        try:
            res = self.session.post(url, headers=headers, data=data, timeout=15).json()
            return res
        except Exception as e:
            self.log(f"辽宁福利魔方: {endpoint} 请求异常 - {e}")
            return None

    def ln_flmf_task(self, is_query_only=False):
        """辽宁福利魔方: 主入口"""
        sid = self.ln_flmf_get_sid()
        if not sid:
            return
        res = self.ln_flmf_api(sid, "addUser")
        if not res or res.get('resultCode') != '0000':
            self.log(f"辽宁福利魔方: 用户初始化失败 - {(res or {}).get('resultMsg', '无响应')}")
            return
        time.sleep(1)
        init_res = self.ln_flmf_api(sid, "signInInit")
        if init_res and init_res.get('resultCode') == '0000':
            init_data = init_res.get('data', {})
            is_signed = init_data.get('isSigned', 0)
            consecutive = init_data.get('consecutiveDays', 0)
            if is_signed:
                self.log(f"辽宁福利魔方: 今日已签到 (连续{consecutive}天)")
            elif is_query_only:
                self.log(f"辽宁福利魔方: 今日未签到 (连续{consecutive}天)")
            else:
                time.sleep(1)
                sign_res = self.ln_flmf_api(sid, "signIn")
                if sign_res and sign_res.get('resultCode') == '0000':
                    self.log(f"辽宁福利魔方: ✅ 签到成功 (连续{consecutive + 1}天)", notify=True)
                else:
                    self.log(f"辽宁福利魔方: 签到失败 - {(sign_res or {}).get('resultMsg', '无响应')}")
        else:
            self.log(f"辽宁福利魔方: 查询签到状态失败 - {(init_res or {}).get('resultMsg', '无响应')}")
        time.sleep(1)
        info_res = self.ln_flmf_api(sid, "getUserInfo")
        if info_res and info_res.get('resultCode') == '0000':
            info = info_res.get('data', {})
            wobi = info.get('woBi', 0)
            sign_times = info.get('signTimes', 0)
            member_wobi = info.get('memberwobi', 0)
            member_trun = info.get('membertrun', 0)
            rights_num = info.get('rightsNum', '0')
            self.log(f"辽宁福利魔方: 沃币{wobi} | 累计签到{sign_times}天 | 会员碎片{member_wobi} | 等级{member_trun} | 权益{rights_num}次", notify=True)
        if is_query_only:
            return
        time.sleep(1)
        task_res = self.ln_flmf_api(sid, "taskList", "refresh=0&nowTask=")
        if task_res and task_res.get('resultCode') == '0000':
            groups = task_res.get('data', {}).get('taskInfoList', [])
            for group in groups:
                tasks = group.get('taskInfoList', [])
                for t in tasks:
                    status = "✅" if t.get('done', 0) > 0 else "⏳"
                    self.log(f"辽宁福利魔方: {status} {t.get('taskName')} ({t.get('done', 0)}/{t.get('count', 0)})")

    def ah_friday_get_entry(self):
        """安徽超级星期五: 获取活动入口ticket"""
        try:
            entry_url = f"{AH_FRIDAY_BASE_URL}/wxopen/hh/activity/superFriday/index?chnlId=app-ty&type=02"
            ticket_res = self.openPlatLineNew(entry_url)
            if not ticket_res or not ticket_res.get('ticket'):
                self.log("安徽超级星期五: 获取入口ticket失败")
                return None
            ticket = ticket_res['ticket']
            mobile = getattr(self, 'account_mobile', getattr(self, 'mobile', ''))
            timestamp = datetime.now().strftime('%Y%m%d%H%M%S')
            postage = hashlib.md5(f"{mobile}{timestamp}".encode()).hexdigest()
            page_url = f"{AH_FRIDAY_BASE_URL}/wxopen/hh/activity/superFriday/index"
            params = {
                "chnlId": "app-ty",
                "type": "02",
                "ticket": ticket,
                "version": COMMON_CONSTANTS["APP_VERSION"],
                "timestamp": timestamp,
                "desmobile": mobile,
                "num": "0",
                "postage": postage,
                "userNumber": mobile
            }
            headers = {
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "User-Agent": COMMON_CONSTANTS["UA"],
            }
            res = self.session.get(page_url, params=params, headers=headers, timeout=15)
            act_ticket = res.cookies.get('ticket', '')
            if not act_ticket:
                for hist_resp in getattr(res, 'history', []):
                    ck = hist_resp.cookies.get('ticket', '')
                    if ck:
                        act_ticket = ck
                        break
                    sc = hist_resp.headers.get('Set-Cookie', '')
                    m = re.search(r'ticket=([^;,\s]+)', sc)
                    if m:
                        act_ticket = m.group(1)
                        break
            if not act_ticket:
                act_ticket = self.session.cookies.get('ticket', domain='') or self.session.cookies.get('ticket', '')
            if not act_ticket:
                cookie_header = res.headers.get('Set-Cookie', '')
                m = re.search(r'ticket=([^;,\s]+)', cookie_header)
                if m:
                    act_ticket = m.group(1)
            if not act_ticket:
                m = re.search(r'ticket[=:]\s*["\']?([a-zA-Z0-9_\-]{8,})', res.text)
                if m:
                    act_ticket = m.group(1)
            if not act_ticket:
                self.log(f"安徽超级星期五: 页面未返回独立ticket，使用入口ticket兜底")
                act_ticket = ticket
            self.log(f"安徽超级星期五: 获取活动ticket成功 ({act_ticket[:12]}...)")
            return {
                "ticket": act_ticket,
                "mobile": mobile,
                "timestamp": timestamp,
                "postage": postage,
                "app_ticket": ticket,
            }
        except Exception as e:
            self.log(f"安徽超级星期五: 获取入口异常 - {e}")
            return None

    def ah_friday_get_items(self, entry_info):
        """安徽超级星期五: 获取奖品列表并匹配目标面额"""
        try:
            url = f"{AH_FRIDAY_BASE_URL}/wxopen/app-activity/AHSecKill/querySecKillInfo"
            headers = {
                "Accept": "application/json, text/plain, */*",
                "Content-Type": "application/json",
                "Origin": AH_FRIDAY_BASE_URL,
                "Cookie": f"ticket={entry_info['ticket']}",
                "User-Agent": COMMON_CONSTANTS["UA"],
            }
            res = self.session.post(url, json={}, headers=headers, timeout=10)
            result = res.json()
            if not result.get('success') and not result.get('data'):
                self.log(f"安徽超级星期五: 查询奖品列表失败 - {result.get('alertMsg', '未知')}")
                return None
            items = result.get('data', {}).get('itemList', [])
            if not items:
                items = result.get('data', []) if isinstance(result.get('data'), list) else []
            target_amount = str(AH_FRIDAY_AMOUNT)
            for item in items:
                item_code = item.get('itemCode', '')
                item_name = item.get('itemName', '')
                if target_amount in item_name or f"hb{target_amount}" in item_code:
                    key_val = item.get('key', '')
                    self.log(f"安徽超级星期五: 匹配到目标 [{item_name}] (code: {item_code})")
                    return {
                        "itemCode": item_code,
                        "itemName": item_name,
                        "key": key_val,
                    }
            item_code = f"AWARD_AHFridaySecKill_10_hb{target_amount}"
            self.log(f"安徽超级星期五: 未从列表匹配到{target_amount}元, 使用默认itemCode: {item_code}")
            return {"itemCode": item_code, "itemName": f"{target_amount}元红包", "key": ""}
        except Exception as e:
            self.log(f"安徽超级星期五: 查询奖品异常 - {e}")
            item_code = f"AWARD_AHFridaySecKill_10_hb{AH_FRIDAY_AMOUNT}"
            return {"itemCode": item_code, "itemName": f"{AH_FRIDAY_AMOUNT}元红包", "key": ""}

    def ah_friday_seckill(self, entry_info, item_info):
        """安徽超级星期五: 批量抢购"""
        ticket = entry_info['ticket']
        item_code = item_info['itemCode']
        key_val = item_info.get('key', '')
        mobile = entry_info['mobile']
        timestamp_str = entry_info['timestamp']
        postage = entry_info['postage']
        referer = (
            f"{AH_FRIDAY_BASE_URL}/wxopen/hh/activity/superFriday/index"
            f"?chnlId=app-ty&type=02&ticket={entry_info['app_ticket']}"
            f"&version={COMMON_CONSTANTS['APP_VERSION']}&timestamp={timestamp_str}"
            f"&desmobile={mobile}&num=0&postage={postage}&userNumber={mobile}"
        )
        success_count = 0
        fail_count = 0
        self.log(f"安徽超级星期五: 开始批量抢购 [{item_info['itemName']}]，共{AH_FRIDAY_SECKILL_TIMES}次")
        for i in range(1, AH_FRIDAY_SECKILL_TIMES + 1):
            try:
                ts = str(int(time.time() * 1000))
                params = {
                    "ticket": ticket,
                    "itemCode": item_code,
                    "time": ts,
                }
                if key_val:
                    params["key"] = key_val
                url = f"{AH_FRIDAY_BASE_URL}/wxopen/app-activity/AHSecKill/lotteryAction"
                headers = {
                    "Accept": "application/json, text/plain, */*",
                    "Content-Type": "application/json",
                    "Origin": AH_FRIDAY_BASE_URL,
                    "Referer": referer,
                    "Cookie": f"ticket={ticket}",
                    "User-Agent": COMMON_CONSTANTS["UA"],
                    "Connection": "keep-alive",
                }
                res = self.session.post(url, params=params, json={}, headers=headers, timeout=5)
                data = res.json()
                if data.get('success'):
                    success_count += 1
                    self.log(f"安徽超级星期五: 🎉 第{i}次抢购成功！{json.dumps(data, ensure_ascii=False)}", notify=True)
                    return True
                else:
                    fail_count += 1
                    alert = data.get('alertMsg', '')
                    if i <= 3 or i % 20 == 0:
                        self.log(f"安徽超级星期五: 第{i}次 - {alert or data.get('statusCode', '未知')}")
                    if "已抢完" in alert or "已结束" in alert or "已领取" in alert:
                        self.log(f"安徽超级星期五: ⚠️ {alert}，停止抢购")
                        break
            except Exception as e:
                fail_count += 1
                if i <= 3:
                    self.log(f"安徽超级星期五: 第{i}次异常 - {e}")
            if i < AH_FRIDAY_SECKILL_TIMES:
                time.sleep(AH_FRIDAY_INTERVAL)
        self.log(f"安徽超级星期五: 抢购完成 (共{AH_FRIDAY_SECKILL_TIMES}次, 失败{fail_count}次)", notify=True)
        return False

    def ah_friday_task(self):
        """安徽超级星期五: 主入口"""
        if not AH_FRIDAY_AMOUNT:
            return
        rc = globalConfig.get("regional_config", {})
        if not rc.get("run_ah_friday", True):
            self.log("安徽超级星期五: ⏭️ 已被子开关关闭，跳过")
            return
        weekday = datetime.now().weekday()
        if weekday != 4:
            self.log(f"安徽超级星期五: 今天不是周五 (当前周{weekday + 1})，跳过")
            return
        self.log(f"安徽超级星期五: 🎯 目标面额 {AH_FRIDAY_AMOUNT}元")
        entry_info = self.ah_friday_get_entry()
        if not entry_info:
            return
        item_info = self.ah_friday_get_items(entry_info)
        if not item_info:
            return
        now = datetime.now()
        target = now.replace(hour=10, minute=0, second=0, microsecond=0)
        wait_seconds = (target - now).total_seconds()
        if wait_seconds > 300:
            self.log(f"安徽超级星期五: ⏳ 距10:00还有 {wait_seconds:.0f}秒，大于5分钟，建议临近时启动")
            return
        if wait_seconds > 0:
            self.log(f"安徽超级星期五: ⏳ 等待开抢 (剩余 {wait_seconds:.1f}秒)...")
            while (datetime.now().replace(hour=10, minute=0, second=0, microsecond=0) - datetime.now()).total_seconds() > 0.3:
                time.sleep(0.1)
            self.log("安徽超级星期五: ⚡ 时间到！开始抢购！")
        else:
            self.log(f"安徽超级星期五: ⚡ 已过10点 {abs(wait_seconds):.1f}秒，直接抢购！")
        self.ah_friday_seckill(entry_info, item_info)

    def woread_encrypt(self, data):
        try:
            key = b'woreadst^&*12345'
            iv = b'16-Bytes--String'
            cipher = AES.new(key, AES.MODE_CBC, iv)
            if isinstance(data, dict):
                data_str = json.dumps(data, separators=(',', ':'), ensure_ascii=False)
            else:
                data_str = str(data)
            pad_len = 16 - (len(data_str.encode('utf-8')) % 16)
            data_str = data_str + chr(pad_len) * pad_len
            ciphertext = cipher.encrypt(data_str.encode('utf-8'))
            hex_str = ciphertext.hex()
            return base64.b64encode(hex_str.encode('utf-8')).decode('utf-8')
        except Exception as e:
            self.log(f"woread_encrypt error: {e}")
            return ""

    def woread_auth(self):
        try:
            product_id = "10000002"
            secret_key = "7k1HcDL8RKvc"
            timestamp = str(round(time.time() * 1000))
            sign_str = f"{product_id}{secret_key}{timestamp}"
            md5_hash = hashlib.md5(sign_str.encode('utf-8')).hexdigest()
            date_str = datetime.now().strftime('%Y%m%d%H%M%S')
            crypt_text_obj = {"timestamp": date_str}
            encoded_sign = self.woread_encrypt(crypt_text_obj)
            url = f"https://10010.woread.com.cn/ng_woread_service/rest/app/auth/{product_id}/{timestamp}/{md5_hash}"
            headers = {
                "Content-Type": "application/json",
                "User-Agent": COMMON_CONSTANTS['UA'],
            }
            res = self.session.post(url, json={"sign": encoded_sign}, headers=headers).json()
            if res.get('code') == "0000":
                self.woread_accesstoken = res.get('data', {}).get('accesstoken')
                return True
            else:
                self.log(f"阅读专区认证失败: {res.get('message')}")
                return False
        except Exception as e:
            self.log(f"woread_auth error: {e}")
            return False

    def woread_login(self):
        try:
            if not hasattr(self, 'woread_accesstoken') or not self.woread_accesstoken:
                if not self.woread_auth():
                    return False
            if not self.token_online:
                self.log("阅读专区: 缺少 token_online，无法登录")
                return False
            token_enc = self.woread_encrypt(self.token_online)
            phone_str = self.account_mobile if self.account_mobile else "13800000000"
            phone_enc = self.woread_encrypt(phone_str)
            timestamp = datetime.now().strftime('%Y%m%d%H%M%S')
            inner_json = json.dumps({
                "tokenOnline": token_enc,
                "phone": phone_enc,
                "timestamp": timestamp
            }, separators=(',', ':'), ensure_ascii=False)
            encoded_sign = self.woread_encrypt(inner_json)
            url = "https://10010.woread.com.cn/ng_woread_service/rest/account/login"
            headers = {
                "Content-Type": "application/json",
                "User-Agent": COMMON_CONSTANTS['UA'],
            }
            if hasattr(self, 'woread_accesstoken') and self.woread_accesstoken:
                headers["accesstoken"] = self.woread_accesstoken
            res = self.session.post(url, json={"sign": encoded_sign}, headers=headers, timeout=15).json()
            if res.get('code') == "0000":
                data = res.get('data', {})
                self.woread_token = data.get('token')
                self.woread_userid = data.get('userid')
                self.woread_userindex = data.get('userindex')
                self.woread_verifycode = data.get('verifycode')
                if data.get('phone'):
                    self.mobile = data['phone']
                self.log("阅读专区: 登录成功")
                return True
            else:
                self.log(f"阅读专区登录失败: {res.get('message')}")
                return False
        except Exception as e:
            self.log(f"woread_login error: {e}")
            return False

    def woread_queryTicketAccount(self):
        try:
            if not hasattr(self, 'woread_token') or not self.woread_token:
                if not self.woread_login():
                     return
            timestamp = datetime.now().strftime('%Y%m%d%H%M%S')
            params = {
                "timestamp": timestamp,
                "phone": self.mobile if self.mobile else "",
                "token": self.woread_token
            }
            sign = self.woread_encrypt(params)
            url = "https://10010.woread.com.cn/ng_woread_service/rest/phone/vouchers/queryTicketAccount"
            headers = {
                "Content-Type": "application/json",
                "User-Agent": COMMON_CONSTANTS['UA'],
            }
            if hasattr(self, 'woread_accesstoken') and self.woread_accesstoken:
                headers["accesstoken"] = self.woread_accesstoken
            res = self.session.post(url, json={"sign": sign}, headers=headers).json()
            if res.get('code') == "0000":
                data = res.get('data', {})
                usable_num = int(data.get('usableNum', 0))
                balance_yuan = "{:.2f}".format(usable_num / 100)
                self.log(f"💰 [资产-阅读红包] 余额: {balance_yuan}元", notify=True)
            else:
                self.log(f"阅读红包查询失败: {res.get('message')}")
        except Exception as e:
            self.log(f"woread_queryTicketAccount error: {e}")


    def woread_get_book_info(self):
        try:
            url1 = "https://10010.woread.com.cn/ng_woread_service/rest/basics/recommposdetail/14856"
            headers = {
                "User-Agent": COMMON_CONSTANTS['UA'],
                "accesstoken": self.woread_accesstoken
            }
            res1 = self.session.get(url1, headers=headers)
            try:
                res1 = res1.json()
            except:
                self.log(f"阅读专区: 获取书架响应非JSON: {res1.text[:100]}")
                return False
            if res1.get('code') == '0000':
                msg_list = res1.get('data', {}).get('booklist', {}).get('message', [])
                if msg_list:
                    self.wr_catid = msg_list[0].get('catindex')
                    self.wr_cntindex = msg_list[0].get('cntindex')
                bind_info = res1.get('data', {}).get('bindinfo', [])
                if bind_info:
                    self.wr_cardid = bind_info[0].get('recommposiindex')
            else:
                self.log("阅读专区: 获取书架失败")
                return False
            if not getattr(self, 'wr_cntindex', None): return False
            timestamp = datetime.now().strftime('%Y%m%d%H%M%S')
            param = {
                "curPage": 1, "limit": 30, "index": self.wr_cntindex, "sort": 0, "finishFlag": 1,
                "timestamp": timestamp,
                "phone": self.mobile if self.mobile else "",
                "token": getattr(self, 'woread_token', ''),
                "userid": getattr(self, 'woread_userid', ''),
                "userId": getattr(self, 'woread_userid', ''),
                "userIndex": getattr(self, 'woread_userindex', ''),
                "verifyCode": getattr(self, 'woread_verifycode', '')
            }
            sign = self.woread_encrypt(param)
            url2 = "https://10010.woread.com.cn/ng_woread_service/rest/cnt/chalist"
            res2_raw = self.session.post(url2, json={"sign": sign}, headers=headers)
            try:
                res2 = res2_raw.json()
            except:
                self.log(f"阅读专区: 获取章节响应非JSON: {res2_raw.text[:100]}")
                return False
            lst = res2.get('list', []) or res2.get('data', {}).get('list', [])
            if lst:
                content = lst[0].get('charptercontent', [])
                if content:
                    self.wr_chapterallindex = content[0].get('chapterallindex')
                    self.wr_chapterid = content[0].get('chapterid')
                    return True
            return False
        except Exception as e:
            self.log(f"阅读专区: 获取书籍信息异常: {e}")
            return False

    def woread_read_process(self):
        if not self.woread_get_book_info():
            self.log("阅读专区: 无法获取书籍信息，跳过阅读")
            return
        headers = {
                "User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 16_6 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/15E148 unicom{version:iphone_c@12.0301}",
                "accesstoken": self.woread_accesstoken
        }
        timestamp = datetime.now().strftime('%Y%m%d%H%M%S')
        phone = self.mobile if self.mobile else ""
        token = getattr(self, 'woread_token', '')
        userid = getattr(self, 'woread_userid', '')
        userindex = getattr(self, 'woread_userindex', '')
        verifycode = getattr(self, 'woread_verifycode', '')
        common_params = {
            "timestamp": timestamp,
            "phone": phone,
            "token": token,
            "userid": userid,
            "userId": userid,
            "userIndex": userindex,
            "userAccount": phone,
            "verifyCode": verifycode
        }
        param = {
          "chapterAllIndex": self.wr_chapterallindex,
          "cntIndex": self.wr_cntindex,
          "cntTypeFlag": "1",
          **common_params
        }
        sign = self.woread_encrypt(param)
        hb_url = f"https://10010.woread.com.cn/ng_woread_service/rest/cnt/wordsDetail?catid={self.wr_catid}&cardid={self.wr_cardid}&cntindex={self.wr_cntindex}&chapterallindex={self.wr_chapterallindex}&chapterseno=1"
        self.session.post(hb_url, json={"sign": sign}, headers=headers)
        add_param = {
          "readTime": "2",
          "cntIndex": self.wr_cntindex,
          "cntType": "1",
          "catid": "0",
          "pageIndex": "",
          "cardid": self.wr_cardid,
          "cntindex": self.wr_cntindex,
          "cnttype": "1",
          "chapterallindex": self.wr_chapterallindex,
          "chapterseno": "1",
          "channelid": "",
          "chapterid": self.wr_chapterid,
          "readtype": 1,
          "isend": "0",
          **common_params
        }
        add_sign = self.woread_encrypt(add_param)
        add_url = "https://10010.woread.com.cn/ng_woread_service/rest/history/addReadTime"
        res = self.session.post(add_url, json={"sign": add_sign}, headers=headers).json()
        res_code = str(res.get('code', ''))
        res_msg = str(res.get('message', ''))
        if res_code == '0000':
            self.log("阅读专区: 模拟阅读成功")
        elif res_code == '9999' or '9999' in res_msg or '不存在阅读记录' in res_msg:
            # addReadTime 返回9999不影响实际阅读结果
            self.log("阅读专区: 模拟阅读成功（阅读记录已提交）")
        else:
             self.log(f"阅读专区: 模拟阅读失败: {res_msg or res}")



    def woread_draw_new(self):
        try:
             headers = {
                "User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 16_6 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/15E148 unicom{version:iphone_c@12.0301}",
                "accesstoken": self.woread_accesstoken
             }
             timestamp = datetime.now().strftime('%Y%m%d%H%M%S')
             param = {
                "activeindex": "8051",
                "timestamp": timestamp, "phone": self.mobile if self.mobile else "", "token": self.woread_token
             }
             sign = self.woread_encrypt(param)
             url = "https://10010.woread.com.cn/ng_woread_service/rest/basics/doDraw"
             res = self.session.post(url, json={"sign": sign}, headers=headers).json()
             if res.get('code') == '0000':
                 prize = res.get('data', {}).get('prizedesc')
                 if prize:
                     self.log(f"阅读专区: 抽奖成功: {prize}", notify=True)
                 else:
                     self.log("阅读专区: 抽奖完成 (未中奖)")
             else:
                 self.log(f"阅读专区: 抽奖失败: {res.get('message')}")
        except Exception as e:
            self.log(f"woread_draw_new error: {e}")

    def woread_task(self):
        self.log("==== 联通阅读 ====")
        if not self.woread_login():
             self.log("阅读专区: 登录失败，跳过任务")
             return
        self.woread_queryTicketAccount()
        self.woread_read_process()
        time.sleep(3)
        self.woread_draw_new()

    def query_market_raffle_records(self, user_token):
        self.log("权益超市: 正在查询抽奖记录...")
        try:
            url = "https://backward.bol.wo.cn/prod-api/market/contactReceive/queryReceiveRecord"
            headers = {
                "Authorization": f"Bearer {user_token}",
                "User-Agent": COMMON_CONSTANTS["MARKET_UA"],
                "Origin": "https://contact.bol.wo.cn",
                "Referer": "https://contact.bol.wo.cn/"
            }
            mobile = getattr(self, "account_mobile", getattr(self, "mobile", ""))
            payload = {
                "isReceive": None,
                "receiveStatus": None,
                "limit": 20,
                "page": 1,
                "mobile": mobile,
                "businessSources": ["3", "4", "5", "6", "99"],
                "isPromotion": 1,
                "returnFormatType": 1
            }
            res = self.session.post(url, json=payload, headers=headers).json()
            if res.get('code') == 200:
                records = res.get('data', {}).get('recordObjs', [])
                if records:
                    display_records = records[:10]
                    self.log(f"权益超市: 最近 {len(display_records)} 条抽奖记录:", notify=True)
                    for item in display_records:
                        self.log(f"    - [{item.get('receiveTime') or ''}] {item.get('recordName')}", notify=True)
                else:
                    self.log("权益超市: 无近期抽奖记录。")
            else:
                self.log(f"权益超市: 查询抽奖记录失败: {res.get('msg')}")
        except Exception as e:
            self.log(f"query_market_raffle_records error: {e}")

    def query_phone_recharge_records(self, user_token):
        self.log("权益超市: 正在查询本月话费抢购记录...")
        try:
            url = "https://backward.bol.wo.cn/prod-api/market/contactReceive/queryReceiveRecord"
            headers = {
                "Authorization": f"Bearer {user_token}",
                "User-Agent": COMMON_CONSTANTS["MARKET_UA"],
                "Origin": "https://contact.bol.wo.cn",
                "Referer": "https://contact.bol.wo.cn/"
            }
            mobile = getattr(self, "account_mobile", getattr(self, "mobile", ""))
            payload = {
                "isReceive": None,
                "receiveStatus": None,
                "limit": 50,
                "page": 1,
                "mobile": mobile,
                "businessSources": ["3", "4", "5", "6", "99"],
                "isPromotion": 1,
                "returnFormatType": 1
            }
            res = self.session.post(url, json=payload, headers=headers).json()
            if res.get('code') == 200:
                records = res.get('data', {}).get('recordObjs', [])
                total_amount = 0.0
                current_month = datetime.now().strftime('%Y-%m')
                count = 0
                for item in records:
                    create_time = item.get('receiveTime') or ''
                    name = item.get('recordName', '')
                    if not create_time or current_month not in create_time:
                        continue
                    if any(k in name for k in ['话费', '充值', '红包']):
                        match = re.search(r'(\d+(\.\d+)?)元', name)
                        if match:
                            amount = float(match.group(1))
                            total_amount += amount
                            count += 1
                if count > 0:
                     self.log(f"💰 [资产-抢购] 本月权益超市话费累计: {total_amount:.2f}元", notify=True)
                else:
                     self.log("权益超市: 本月暂无话费抢购记录")
            else:
                self.log(f"权益超市: 查询话费记录失败: {res.get('msg')}")
        except Exception as e:
            self.log(f"query_phone_recharge_records error: {e}")

    def sign_query_my_prizes(self):
        self.log("正在查询账户明细 (抢兑)...")
        try:
            url = "https://act.10010.com/SigninApp/convert/phoneDetails"
            form = {
                "log_type": "1",
                "number": "1",
                "list_num": ""
            }
            headers = {"Origin": "https://img.client.10010.com"}
            res = self.request("post", url, data=form, headers=headers)
            if not res: return
            result = res.json()
            if result.get('status') == '0000':
                data = result.get('data', {}).get('detailedBO', [])
                if data and isinstance(data, list):
                     logged_count = 0
                     for item in data:
                         if logged_count >= 5: break
                         remark = item.get('remark', '')
                         buss_name = item.get('from_bussname', '')
                         if "兑换" in remark or "兑换" in buss_name:
                             if logged_count == 0:
                                 self.log(f"📋 [账户明细] 最近 5 条记录:", notify=True)
                             order_time = item.get('order_time', '')
                             amount = item.get('booksNumber') or item.get('books_number') or "0"
                             self.log(f"   🎁 [抢兑] {order_time} | {remark} (变动:{amount})", notify=True)
                             logged_count += 1
                     if logged_count == 0:
                         self.log("[账户明细] 暂无兑换记录")
                else:
                    self.log("[账户明细] 暂无兑换记录")
            else:
                self.log(f"[账户明细] 查询异常: {result.get('msg', 'Result Error')}")
        except Exception as e:
            self.log(f"sign_query_my_prizes error: {e}")

    def sign_task_main(self):
        self.log("==== 签到区 ====")
        self.sign_getTelephone(is_initial=True)
        self.sign_getContinuous(is_query_only=False)
        self.sign_month_sign_gift()
        self.sign_getTaskList()
        sc = globalConfig.get("sign_config", {})
        if sc.get("run_grab_coupon", False):
            self.sign_grabCoupon()
        else:
            self.log("签到区-抢话费券: ⏭️ 已被子开关关闭，跳过")
        self.sign_getTelephone()
        self.sign_query_my_prizes()

    def execute_daily_tasks(self, query_only=False):
        if query_only:
            self.log("📋 [查询模式] 仅查询资产，跳过任务执行", notify=True)
            try:
                self.queryRemain()
                if globalConfig.get("enable_sign", True):
                    try:
                        self.sign_getContinuous(is_query_only=True)
                        self.sign_month_sign_gift(is_query_only=True)
                        self.sign_getTelephone()
                    except Exception as e:
                        self.log(f"首页签到查询异常: {e}")
                    try:
                        self.sign_query_my_prizes()
                    except Exception as e:
                        self.log(f"抢兑记录查询异常: {e}")
                if globalConfig.get("enable_ttlxj", True):
                    try:
                        self.ttlxj_task(is_query_only=True)
                    except Exception as e:
                        self.log(f"天天领现金查询异常: {e}")
                if globalConfig.get("enable_ttxc", True):
                    try:
                        self.ttxc_task(is_query_only=True)
                    except Exception as e:
                        self.log(f"通通乡村查询异常: {e}")
                if globalConfig.get("enable_market", True):
                    try:
                        self.market_task(is_query_only=True)
                    except Exception as e:
                        self.log(f"权益超市查询异常: {e}")
                if globalConfig.get('enable_jfmall', True):
                    self.jfmall_task(is_query_only=True)
                if globalConfig.get("enable_woread", True):
                    try:
                        self.woread_queryTicketAccount()
                    except Exception as e:
                        self.log(f"联通阅读查询异常: {e}")
                if globalConfig.get("enable_aiting", True):
                    try:
                        self.aiting_task(is_query_only=True)
                    except Exception as e:
                        self.log(f"联通爱听查询异常: {e}")
                if globalConfig.get("enable_security", True):
                    try:
                        self.securityButlerTask(is_query_only=True)
                    except Exception as e:
                        self.log(f"安全管家查询异常: {e}")
                if globalConfig.get("enable_ltyp", True):
                    try:
                        self.ltyp_task(is_query_only=True)
                    except Exception as e:
                        self.log(f"联通云盘查询异常: {e}")
                if globalConfig.get('enable_kcard', True):
                    self.kcard_task(is_query_only=True)
                if globalConfig.get('enable_customer_day', True):
                    self.customer_day_task(is_query_only=True)
                if globalConfig.get("enable_wostore", True):
                    try:
                        self.wostore_cloud_task(is_query_only=True)
                    except Exception as e:
                        self.log(f"沃云手机查询异常: {e}")
                if globalConfig.get("enable_regional", True):
                    try:
                        self.regional_task(is_query_only=True)
                    except Exception as e:
                        pass
            except Exception as e:
                self.log(f"查询异常: {e}")
            return
        if globalConfig.get("enable_sign", True):
            self.sign_task_main()
        else:
            self.log("==== 签到区 ====")
            self.log("⏭️ 已被总开关关闭，跳过")
        if globalConfig.get("enable_ltzf", True):
            self.ltzf_task()
        else:
            self.log("==== 联通祝福 ====")
            self.log("⏭️ 已被总开关关闭，跳过")
        if globalConfig.get("enable_ttlxj", True):
            self.ttlxj_task()
        else:
            self.log("==== 天天领现金 ====")
            self.log("⏭️ 已被总开关关闭，跳过")
        if globalConfig.get("enable_ttxc", True):
            self.ttxc_task()
        else:
            self.log("==== 通通乡村 ====")
            self.log("⏭️ 已被总开关关闭，跳过")
        if globalConfig.get("enable_market", True):
            self.market_task()
        else:
            self.log("==== 权益超市 ====")
            self.log("⏭️ 已被总开关关闭，跳过")
        if globalConfig.get('enable_jfmall', True):
            self.jfmall_task()
        if globalConfig.get('enable_customer_day', True):
            self.customer_day_task()
        if globalConfig.get("enable_woread", True):
            self.woread_task()
        else:
            self.log("==== 联通阅读 ====")
            self.log("⏭️ 已被总开关关闭，跳过")
        need_cooldown = globalConfig.get("enable_woread", True) and globalConfig.get("enable_aiting", True)
        if need_cooldown:
            self.log("⏳ 等待120秒（阅读冷却：联通限制两次阅读间隔2分钟）...")
            time.sleep(120)
        if globalConfig.get("enable_aiting", True):
            self.aiting_task()
        else:
            self.log("==== 联通爱听 ====")
            self.log("⏭️ 已被总开关关闭，跳过")
        if globalConfig.get("enable_security", True):
            self.securityButlerTask()
        else:
            self.log("==== 安全管家 ====")
            self.log("⏭️ 已被总开关关闭，跳过")
        if globalConfig.get("enable_ltyp", True):
            self.ltyp_task()
        else:
            self.log("==== 联通云盘 ====")
            self.log("⏭️ 已被总开关关闭，跳过")
        if globalConfig.get('enable_kcard', True):
            self.kcard_task()
        if globalConfig.get("enable_wostore", True):
            self.wostore_cloud_task()
        else:
            self.log("==== 沃云手机 ====")
            self.log("⏭️ 已被总开关关闭，跳过")
        if globalConfig.get("enable_regional", True):
            self.regional_task()
        else:
            self.log("==== 区域专区 ====")
            self.log("⏭️ 已被总开关关闭，跳过")

def cross_view_security_share_keys(users):
    participants = [
        u for u in users
        if getattr(u, "sec_ai_share_key", "") and getattr(u, "sec_token", "") and getattr(u, "sec_share_task_code", "")
    ]
    if not participants:
        return
    if len(participants) < 2:
        participants[0].log("联通助理-分享AI助手对话：仅 1 个账号拿到分享key，跳过跨账号互看")
        return
    print("")
    print("========= 联通助理-开始跨账号查看AI分享对话 =========")
    n = len(participants)
    for i, viewer in enumerate(participants):
        target = participants[(i + 1) % n]
        viewer.log(f"联通助理-分享AI助手对话：查看账号[{target.index}]分享")
        try:
            viewer.sec_view_share_detail(target.sec_ai_share_key, viewer.sec_token)
        except Exception as e:
            viewer.log(f"联通助理-分享AI助手对话：互看异常 {e}")
        time.sleep(2)
    for u in participants:
        try:
            u.sec_refresh_security_context(refresh_secret=True)
            u.sec_finalize_share_ai_task()
            u.sec_recover_pending_claims(rounds=2, delay=6, refresh_context=True)
        except Exception as e:
            u.log(f"联通助理-分享AI助手对话：互看后领奖异常 {e}")

def do_notify(users):
    if not globalConfig.get("enable_notify", True):
        print("推送通知已关闭")
        return
    notify_content = []
    for u in users:
        if u.notify_logs:
            phone = u.mobile or u.account_mobile
            phone_str = mask_str(phone) if phone else ""
            notify_content.append(f"【账号{u.index}】{phone_str}")
            notify_content.extend(u.notify_logs)
            notify_content.append("")
    if notify_content:
        content = "\n".join(notify_content)
        try:
            from notify import send
            send(f"中国联通 {SCRIPT_VERSION}", content)
            print(f"推送成功 (内容长度: {len(content)})")
        except Exception as e:
            print(f"推送失败，可能未配置 notify.py: {str(e)}")
    else:
        print("无推送内容")

def main():
    global GRAB_AMOUNT
    print(f"[{datetime.now().strftime('%H:%M:%S')}] [Script Start] chinaUnicom Python {SCRIPT_VERSION}")
    cookies = os.environ.get("chinaUnicomCookie", "")
    if not cookies:
        print("[-] 未在环境变量 chinaUnicomCookie 中找到配置")
        sys.exit(1)
    accounts = [c for c in re.split(r'[&\n]', cookies) if c.strip()]
    print(f"[{datetime.now().strftime('%H:%M:%S')}] 发现 {len(accounts)} 个账号")
    print("")
    users = []
    for idx, config in enumerate(accounts):
        u = UserService(idx + 1, config.strip())
        users.append(u)
        if u.appId:
             print(f"账号[{idx+1}] 识别到 Token#AppId 模式")
        elif u.account_mobile:
             print(f"账号[{idx+1}] 识别到账号密码模式: {mask_str(u.account_mobile)}")
    print(f"共找到{len(accounts)}个账号")
    print("")
    env_amount = os.environ.get("UNICOM_GRAB_AMOUNT", "")
    if env_amount and env_amount.isdigit():
        GRAB_AMOUNT = int(env_amount)
    query_only = os.environ.get("UNICOM_TEST_MODE", "").strip().lower() == "query"
    if query_only:
        print("[Test Mode] 仅查询模式，跳过任务执行")
    sc = globalConfig.get("sign_config", {})
    mc = globalConfig.get("market_config", {})
    rc = globalConfig.get("regional_config", {})
    grab_mode = False
    ah_friday_grab = False
    hour = datetime.now().hour
    current_min = datetime.now().minute
    is_friday = datetime.now().weekday() == 4
    if not query_only:
        if sc.get("run_grab_coupon", False) and globalConfig.get("enable_sign", True):
            if hour in [9, 17] and (58 <= current_min <= 59):
                grab_mode = True
        if (AH_FRIDAY_AMOUNT and is_friday and rc.get("run_ah_friday", True)
                and globalConfig.get("enable_regional", True)
                and hour == 9 and (58 <= current_min <= 59)):
            ah_friday_grab = True
            grab_mode = True
    print("-" * 36)
    switch_map = [
        ("enable_sign",     "首页签到"),
        ("enable_ltzf",     "联通祝福"),
        ("enable_ttlxj",    "天天领现金"),
        ("enable_ttxc",     "通通乡村"),
        ("enable_market",   "权益超市"),
        ("enable_jfmall",   "积分商城"),
        ("enable_woread",   "联通阅读"),
        ("enable_aiting",   "联通爱听"),
        ("enable_security", "安全管家"),
        ("enable_ltyp",     "联通云盘"),
        ("enable_wostore",  "沃云手机"),
        ("enable_regional", "区域专区"),
    ]
    for key, label in switch_map:
        enabled = globalConfig.get(key, True)
        if grab_mode:
            if key == "enable_sign" and sc.get("run_grab_coupon", False):
                status = "运行(仅抢兑)"
            elif key == "enable_regional" and ah_friday_grab:
                status = "运行(安徽抢红包)"
            else:
                status = "跳过(抢兑模式)"
        elif query_only:
            status = "仅查询" if enabled else "关闭"
        else:
            status = "运行" if enabled else "关闭"
        print(f"{label}设置为: {status}")
        if key == "enable_sign" and enabled and not query_only:
            print(f"  └─ 抢话费券: {'开启' if sc.get('run_grab_coupon', False) else '关闭'}")
        if key == "enable_regional" and enabled and not query_only:
            ah_status = "开启" if rc.get("run_ah_friday", True) and AH_FRIDAY_AMOUNT else "关闭"
            print(f"  └─ 安徽超级星期五: {ah_status}" + (f" (面额{AH_FRIDAY_AMOUNT}元)" if AH_FRIDAY_AMOUNT else ""))
        if key == "enable_market" and enabled and not query_only and not grab_mode:
            print(f"  └─ 做任务: {'开启' if mc.get('run_task', True) else '关闭'}")
            print(f"  └─ 抽奖: {'开启' if mc.get('run_draw', True) else '关闭'}")
            print(f"  └─ 自动领奖: {'开启' if mc.get('run_claim', False) else '关闭'}")
    print(f"推送通知设置为: {'开启' if globalConfig.get('enable_notify', True) else '关闭'}")
    print(f"设备ID刷新: {'强制刷新' if globalConfig.get('refresh_device_id', False) else '使用缓存'}")
    print("-" * 36)
    print("")
    if grab_mode:
        print(f"⏰ [自动触发] 检测到抢兑时间点 ({hour}:{current_min:02d})，进入并发抢兑模式")
        tasks_desc = []
        if sc.get("run_grab_coupon", False) and globalConfig.get("enable_sign", True):
            tasks_desc.append(f"{GRAB_AMOUNT}元话费券")
        if ah_friday_grab:
            tasks_desc.append(f"安徽{AH_FRIDAY_AMOUNT}元红包")
        print(f"🚨🚨🚨 [抢兑模式已启动] 目标: {' + '.join(tasks_desc)} 🚨🚨🚨")
        print("")
        from concurrent.futures import ThreadPoolExecutor

        def run_grab_task(u):
            if not u.configure_proxy():
                u.log('代理不可用，跳过该账号')
                return
            if u.ensure_login():
                sub_futures = []
                with ThreadPoolExecutor(max_workers=2) as sub_executor:
                    if sc.get("run_grab_coupon", False) and globalConfig.get("enable_sign", True):
                        sub_futures.append(sub_executor.submit(u.sign_grabCoupon))
                    if ah_friday_grab:
                        sub_futures.append(sub_executor.submit(u.ah_friday_task))
                    for f in sub_futures:
                        try:
                            f.result()
                        except Exception as e:
                            u.log(f"抢兑子任务异常: {e}")
            else:
                u.log("登录流程失败，跳过该账号")

        print(f"🚀 [并发模式] 启动 {len(accounts)} 个账号同时抢兑...")
        with ThreadPoolExecutor(max_workers=len(accounts)) as executor:
            futures = [executor.submit(run_grab_task, u) for u in users]
            for future in futures:
                try:
                    future.result()
                except Exception as e:
                    print(f"[-] Thread Error: {e}")
        do_notify(users)
        return
    print("🚀 开始串行执行日常任务...")
    print("")
    for u in users:
        print("")
        print(f"🔄 正在初始化账号[{u.index}]...")
        if not u.configure_proxy():
            u.log('代理不可用，跳过该账号')
            continue
        if u.ensure_login():
             print("")
             print(f"------------------ 账号[{u.index}][{mask_str(u.account_mobile)}] ------------------")
             print("")
             u.execute_daily_tasks(query_only=query_only)
             print("⏳ 账号处理完毕，等待 2 秒...")
             time.sleep(2)
        else:
             u.log("登录流程失败，跳过该账号")
    cross_view_security_share_keys(users)
    do_notify(users)
if __name__ == "__main__":
    main()



