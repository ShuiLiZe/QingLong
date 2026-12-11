# QQ音乐 · 每日签到 + 做任务（青龙）

纯标准库 Python，不依赖 requests / 第三方签名库。11 个模块全部可单独开关，重复跑不会重复领。

```
script/qqmusic/
├── qqmusic_checkin.py   # 单文件自包含主脚本（带 cron: 5 8 * * *，青龙只认这一个，不依赖其他模块）
└── tests/              # mock_qqmusic.py.test（mock 服务）+ test_auth_codes.py.test + test_credential_fallback.py.test
```

## 环境变量

| 变量 | 必填 | 说明 |
| --- | --- | --- |
| `QQMUSIC_CK` | 是 | 多账号换行，每行 `uin#qm_keyst`，可写 `备注#uin#qm_keyst` |
| `QM_KEY` / `QM_UIN` | 否 | 兼容旧写法（多账号共用一个 uin 是错的，只建议单账号过渡用） |
| `QQMUSIC_MODULES` | 否 | 增量开关，如 `-vip_lottery,+coin_lottery_draw` |
| `QQMUSIC_MOD_<KEY>` | 否 | 单模块开关，如 `QQMUSIC_MOD_COIN_LOTTERY_DRAW=1` |
| `QQMUSIC_DATA_DIR` | 否 | 续期缓存目录，默认 `/ql/data/qqmusic`（青龙持久卷，容器重建不丢） |
| `QQMUSIC_PUSH` | 否 | `0` 关闭推送，只打日志 |
| `QQMUSIC_PUSH_ALWAYS` | 否 | `0` 表示「全都没变化就不推送」，默认每天推一条 |
| `QQMUSIC_DAILY_TASK_ACT_ID` 等 | 否 | 活动 ID 覆盖（腾讯换活动时不用改代码） |
| `QQMUSIC_API_SIGNED` / `QQMUSIC_API_SIGNED_FALLBACK` | 否 | 仅测试用：改签名通道主站/镜像地址（默认 `u6.y.qq.com`，镜像 `u.y.qq.com`） |

`uin` 是 QQ 号数字，`qm_keyst` 是以 `Q_H_L_` 开头的长串。**不要把 uin 和 key 写反**，写反了脚本会跳过并提示。

## 用法

```bash
python3 qqmusic_checkin.py            # 正常跑：签到 + 做任务 + 推送
python3 qqmusic_checkin.py --check    # 只读体检：不签到、不领取、不推送，退出码 2 = 有账号需重新登录
python3 qqmusic_checkin.py --debug    # 打印脱敏后的接口回包
python3 qqmusic_checkin.py --only vip_sign,coin_sign   # 只跑指定模块
python3 qqmusic_checkin.py --fresh    # 忽略本地缓存的续期 key
```

青龙：定时任务 `5 8 * * *`，命令 `task script/qqmusic/qqmusic_checkin.py`（或直接 `python3 script/qqmusic/qqmusic_checkin.py`）。

## 模块

| key | 名称 | 默认 | 说明 |
| --- | --- | --- | --- |
| `task_center_sign` | 任务中心签到 | 开 | 每日成长值 |
| `vip_sign` | 福利站签到 | 开 | 会员月签，回显本月已签天数与当日奖励 |
| `coin_sign` | 金币中心签到 | 开 | 签到 + 领当天签到任务奖励 |
| `coin_lottery_sign` | 金币抽奖签到 | 开 | 附属签到（拿抽奖券） |
| `coupon` | 星愿礼券 | 开 | 领可领礼券，带「共/可领/已领」统计 |
| `incentives` | 旅程激励 | 开 | 赛季里程奖励 |
| `month_milestone` | 月里程碑 | 开 | 月签满 28 天奖励 |
| `monthly_gift` | 月度好礼 | 开 | 好礼池有库存才领 |
| `vip_lottery` | 臻享抽奖 | 开 | 有次数才抽，最多 3 次 |
| `daily_task_claim` | 每日任务领奖 | 开 | 只领服务端判定「已完成」的任务 |
| `coin_lottery_draw` | 金币抽奖 | **关** | 消耗金币，需显式打开 |

**不做**：伪造听歌/分享上报、刷时长、广告任务、临时收藏/关注、红包雨、自动补签、任何绕过风控的操作。

## App 端（金币中心 / 活动中心）任务

主脚本内置的 App 端逻辑复刻手机 App 的同一套 h5 签名接口（`qm_keyst` 通用，无需额外抓 App 凭证）。
任务清单来自 `FloorManagerSvr/GetFloors`（PageID `18NtBy` 的 71/98/100/99/77 楼层 + `songpopup` 的 81/84/85），
领取走 `ActTaskNewSvr/AwardTaskPrize`。

| 模块 | 默认 | 说明 |
| --- | --- | --- |
| `app_task_claim` | 开 | 楼层 + 定时宝箱（`ZGp4ja`）+ 金币连签（`Z25hHGi`）里所有 `State==2` 的任务一次领完，实测单轮 +254 金币 |
| `app_task_report` | 关 | 查询待在官方 App 完成的听歌、分享和收藏任务数量 |
| `app_ad_task` | 关 | 查询待在官方 App 完成的视频和广告任务数量 |

> 楼层里的任务文案含「听歌 / 收藏 / 分享 / 看视频」四类，脚本只做**已由服务端判定完成**（`State==2`）的领奖，
> 不伪造播放、不刷广告进度，避免风控。

## 与底稿的差异

底稿：[cbywyz/ha-qqmusic-checkin](https://github.com/cbywyz/ha-qqmusic-checkin)（单账号、7 个会员侧模块、无推送、无脱敏）。

1. **多账号**：`QQMUSIC_CK` 每行独立 uin + key，按 uin 去重，逐账号隔离执行，一个号炸不影响别的号。
2. **新增 4 个金币侧模块**（来自 [MaYIHEI/paperclip](https://github.com/MaYIHEI/paperclip) 的 qqmusic.js 接口参考）：金币中心签到、金币抽奖签到、每日任务领奖、金币抽奖。
3. **只读体检** `--check`，以及「已签/已领」判定全部前置（重复跑只输 ➖，不产生多余请求）。
4. **续期缓存**：key 续期后写 `/ql/data/qqmusic/qmkey_<uin>.txt`（0600），容器重建不掉；续期失败自动退到旧 key，不中断。
5. **推送**：一条汇总，优先青龙自带 `notify.py`，退 `sendNotify`，再退仓库内 `notification.py`，都没有就只打日志。
6. **脱敏**：日志/推送里 key 变 `Q_H_L_***xxxx`，uin 变 `54***321`；`--debug` 回包也走同一套替换。
7. **账号名**用接口实时昵称（`GetLoginUserInfo`），取不到退备注，再退「账号N」。
8. 模块开关 + 单项 try/except 隔离；退出码：0 全好 / 1 有失败 / 2 有账号需重新登录。

## 两条通道与镜像兜底

- **小程序通道**（`u.y.qq.com/cgi-bin/musicu.fcg`，`comm.authst` 鉴权、无需签名）：金币中心、金币抽奖签到、每日任务、昵称。凭证与 h5 通用。
- **h5 签名通道**（`u6.y.qq.com/cgi-bin/musics.fcg`，`g_tk` + `zzc` 签名 + Cookie）：会员福利站那一整套 `vipcgi`，以及凭证续期。
- `u6` 在个别网络/代理下 TLS 会被掐（`SSL: UNEXPECTED_EOF_WHILE_READING`），脚本遇到网络层失败会自动换 `u.y.qq.com/cgi-bin/musics.fcg` 重试同一份签名请求；**业务码不会触发切换**，所以「凭证过期」不会被误当成「站点挂了」。
- 鉴权码判定：外层/内层 `2000`、以及 `1000`（凭证不合法）一律当掉登录处理（触发续期或提示重抓）；其余业务码只当普通失败。

## 本地测试（没真凭证也能跑）

```bash
python3 tests/mock_qqmusic.py.test 8899 &
QQMUSIC_API_SIGNED=http://127.0.0.1:8899/cgi-bin/musics.fcg \
QQMUSIC_API_MINA=http://127.0.0.1:8899/cgi-bin/musicu.fcg \
QQMUSIC_DATA_DIR=/tmp/qqtest QQMUSIC_FAST=1 QQMUSIC_PUSH=0 \
QQMUSIC_CK='123456789#Q_H_L_MOCKKEY0000' \
python3 qqmusic_checkin.py
```

mock 服务模拟「没签 → 签完 → 再跑就是已签」的状态机，第二次跑应该全是 ➖；`MOCK_EXPIRE=1` 起另一份能测凭证失效路径。

鉴权码分类单测（不联网，纯桩）：

```bash
python3 tests/test_auth_codes.py.test     # 期望 7/7
```

## 单文件验收记录（2026-12-11）

| 项目 | 已核实的结果 | 待办 |
| --- | --- | --- |
| 青龙主入口 | 已部署单文件到脚本目录和订阅工作副本。容器体检能读取账号。定时任务为每天 08:05。 | 定时声明移到文件头的修订目前只在本地。 |
| 离线回归 | 鉴权分类 7/7，缓存回退 7/7。模拟环境连续运行两次，第二次无重复领奖。模拟失效凭证体检退出码为 2。 | 真实账号仍需独立验收。 |
| 每日签到 | 生产账号体检返回 2，现有凭证续期失败。 | 账号持有人完成官方登录后，重新体检并核对 11 个默认任务的逐项结果。 |
| 订阅同步 | 青龙订阅 YG224586/QingLong，本地 origin 指向 ShuiLiZe/QingLong。旧模块和测试脚本在面板仍有独立任务。 | 确认目标仓库和推送权限后核对同步结果，再清理旧任务。 |
| App 行为和广告 | 项目历史记录包含行为上报被拒的结果；本次仅验证了默认任务的模拟流程。 | 当前版本的设备端完成状态、广告奖励到账及 LSP 设备验证均待核实。 |
| 领现金入口 | 本次缺少可复核的页面结果。 | 待官方 App 页面确认入口和活动状态。 |

## 实测记录（2026-12-01，真实账号）

单账号（昵称 POP）在本机跑通，两个问题顺手记下来：

1. **`month` 必须传 int**。`GetMonthSignInData` / `GetMonthSignInMilestoneIncentive` 传 `"202612"`（字符串）会被服务端当成非法参数，回 `{"code":0}` 外层 + 内层 `code=10006`，看起来像「鉴权失败」，其实是参数类型错。脚本现在统一 `int(now_cn().strftime("%Y%m"))`。
2. **`Ret=20028` 是「今天还没签」**，不是错误。任务中心查询只有 `Ret=20019` 才代表已签；把 20028 当失败会误报（已经踩过一次）。
3. 主站 `u6` 在本机代理下 TLS 必挂，镜像 `u.y.qq.com` 一直可用 → 现在一次失败就把镜像「粘住」30 分钟（`_mirror_until`），全流程从 170 秒降到 28 秒。

一次真实运行的产出参考：任务中心 +15 成长值、福利站 +15 成长值、金币中心签到、金币抽奖签到、臻享抽奖 7 次（50/50/5/50/20/5/5 成长值）、每日任务 9 个奖励共 +305 金币；星愿礼券/旅程激励因 `seasonID=0`（本赛季未开）跳过，月度好礼两个池都是 `poolStatus=3 / 库存 0`，月里程碑因当月签到天数不够跳过。第二次跑全 ➖，幂等成立。

## 凭证过期怎么办

`qm_keyst` 约 72 小时有效，脚本每次运行首尾各续期一次（`QQConnectLogin.LoginServer/QQLogin`），只要不是连续 3 天没跑，理论上一直续得上。真的过期了，日志/推送会写「需要重新抓 qm_keyst」：浏览器登录 [y.qq.com](https://y.qq.com) → F12 → Application → Cookies → `qm_keyst`，按 `uin#qm_keyst` 更新 `QQMUSIC_CK`。

## 青龙部署

```bash
# 1. 脚本
# 在本地脚本目录执行（目标为已挂载的青龙脚本目录）
install -D -m 644 qqmusic_checkin.py /ql/data/scripts/YG224586_QingLong/script/qqmusic/qqmusic_checkin.py

# 2. 凭证（600，别进 git）
mkdir -p /ql/data/qqmusic && chmod 700 /ql/data/qqmusic
printf 'uin#qm_keyst\n' > /ql/data/qqmusic/ck.txt && chmod 600 /ql/data/qqmusic/ck.txt

# 3. 定时任务
#    青龙任务命令：task YG224586_QingLong/script/qqmusic/qqmusic_checkin.py
#    定时表达式：5 8 * * *
```

`run.sh` 负责注入 `QQMUSIC_CK`（读 ck.txt）与 `QQMUSIC_DATA_DIR=/ql/data/qqmusic`；
青龙定时任务直接调用 `qqmusic_checkin.py` 时也支持文件配置。已配置账号环境变量时优先使用环境变量，否则从数据目录读取 `ck.txt`，默认路径为 `/ql/data/qqmusic/ck.txt`。

更新凭证后，在与定时任务相同的环境中运行 `python3 qqmusic_checkin.py --fresh --check`。`--fresh` 跳过旧缓存，`--check` 只做体检。退出码为 2 表示仍有账号需要重新登录。
