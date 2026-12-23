# QingLong

## 脚本

> 辅助脚本已全部并入所属主脚本：`O站每日任务.py` 的 `--self-test`/`--it-cf`/`--it-paste`/`--solver`、`Tekqart每日打卡.py` 的 `--self-test`；仓库不再保留独立的英文小脚本。

| 脚本 | 说明 | 环境变量 |
| --- | --- | --- |
| `恩山论坛.py` | 恩山无线论坛每日签到，多账号，显示昵称/当前积分/本次获得 | `enshanCookie`（必填）、`enshanUA`（可选） |
| `品赞签到.py` | IPZAN 每周领取 IP | `Pzandaili` |
| `中国联通.py` | 联通 App 任务合集 | 见脚本内说明 |

### 恩山论坛.py 配置

- `enshanCookie`：填浏览器登录 `www.right.com.cn` 后的整段 Cookie 字符串（需包含 `rHEX_2132_auth`、`rHEX_2132_saltkey` 等）。
  多账号用 `&` 或换行分隔（Cookie 自身含 `;` 和 `=`，不要用它们分隔）。
- `enshanUA`（可选）：自定义 User-Agent，不填用默认桌面 Chrome UA。
- 定时规则建议：`30 8 * * *`。
- 推送：自动调用青龙自带 `notify.py`，所有账号跑完汇总推送一次。

## 根目录单文件任务

- `QQ音乐签到.py` 每天 08:05 执行，读取 `QQMUSIC_CK` 或 `/ql/data/qqmusic/ck.txt`。用 `--check` 体检。凭证过期时用 `login` 子命令扫码（手机 QQ 确认，自动写回 ck，无需抓包）。
  乐迷模块 `fan_auto` 默认在 `fan_guard` 后运行。单独运行用 `python3 QQ音乐签到.py --only fan_auto`，追加 `--check --no-push` 可只查询。每个账号默认有 300 秒处理勋章，可通过 `QQMUSIC_FAN_BUDGET` 调整；设置 `QQMUSIC_MODULES=-fan_auto` 可关闭。
  吃饭和睡觉打卡默认关闭，可在青龙另建定时任务。定时规则按北京时间配置，两项都支持追加 `--check` 查看当前状态。

  | 活动 | 青龙命令 | 定时规则 |
  | --- | --- | --- |
  | 吃饭补贴 | `python3 QQ音乐签到.py --only meal_checkin --no-push` | `10 6,11,17,21 * * *` |
  | 睡觉和起床打卡 | `python3 QQ音乐签到.py --only sleep_checkin --no-push` | `5 6,12,14,21 * * *` |

  吃饭补贴以接口当天返回的饭点为准。睡觉模块在服务端开放时提交对应的睡觉或起床打卡，起床后尝试领取基础奖励。若服务端要求在 App 内验证，日志会提示。广告加奖需在 App 内完成。

  `fan_album` 默认关闭，只收藏「收藏新歌(限时)」任务指定的专辑。先用 `python3 QQ音乐签到.py --only fan_tasks --check --no-push` 查看歌手、专辑编号和进度；把编号写入 `QQMUSIC_FAN_ALBUM_ID`，或填 `auto` 让每次运行挑一张尚未收藏的任务专辑。首次运行会把专辑加入本人收藏，日志会给出收藏列表复查结果和本勋章乐迷值变化。指定编号时，已收藏的专辑会跳过。`auto` 每次重新挑选，下一次运行可能收藏另一张。青龙命令为 `python3 QQ音乐签到.py --only fan_album --no-push`，追加 `--check` 可先查看本次会选哪张。

  App 行为类任务 `app_task_report` 默认关闭：用 App 同款通道模拟收藏歌曲（Type 8）、收藏歌单（9）、收藏有声书（36）、关注歌手（13），动作成功后会撤销临时收藏并重查任务状态，可领奖励由 `app_task_claim` 统一领取。单独运行用 `python3 QQ音乐签到.py --only app_task_report --no-push`，追加 `--check` 只查看待办不动作；设置 `QQMUSIC_MODULES=+app_task_report` 可在日常运行中启用。其余 App 限定任务（听歌、分享、看视频广告）仍会如实显示「待在官方 App 完成 N 项」。

- `O站每日任务.py` 每天 08:15 执行，读取 `OPENORIGIN_COOKIE`。用 `--check-only` 查看进度。
- `Tekqart每日打卡.py` 每天 08:35 执行，读取 `TEKQART_COOKIE`。用 `--check` 查看状态。
- `小黑盒签到.py` 每天 09:15 执行（青龙任务 46），读取 `HEYBOX_CONFIG_FILE`。用 `--check` 查看签到状态。

## O站（OpenOrigin）每日任务

脚本 `O站每日任务.py`。站点 `https://openorigin.link` 挂在 Cloudflare 后面，datacenter 出口（青龙 VPS）
常被下发**管理型验证**：`HTTP 403` + 响应头 `cf-mitigated: challenge`。纯 `requests` 必被拦，
因为缺两样：浏览器 TLS/JA3/JA4/HTTP2 指纹，以及与该出口 IP 绑定、同 UA 的 `cf_clearance`。

脚本已做三层处理：

1. **默认 `curl_cffi` 伪装真实 Chrome 指纹**（`OPENORIGIN_IMPERSONATE`，默认 `chrome131`），
   自动降级 `chrome124`/`chrome120`；装不上 curl_cffi 时退回 `requests` 并带 Chrome UA。
2. **FlareSolverr 自动取 `cf_clearance`**：命中验证时调用 FlareSolverr 解一次，拿到通行证后重试并缓存
   到 `data/openorigin_cf.json`，后续运行直接复用。
3. **直接粘贴通行证**：把浏览器里拿到的 `cf_clearance` 放进 `OPENORIGIN_COOKIE`，并设 `OPENORIGIN_UA`
   为该浏览器的 UA 即可，无需额外服务。

> 关键约束：`cf_clearance` 绑定**签发它的出口 IP + UA**。青龙 VPS 被拦，就必须在**同一台 VPS**
> 上解验证——所以 FlareSolverr 要跑在和青龙同一出口 IP 的机器/容器里。

### 环境变量

| 变量 | 说明 |
| --- | --- |
| `OPENORIGIN_COOKIE` | 必填，本站登录 Cookie（可分号串联；含 `cf_clearance` 亦可） |
| `OPENORIGIN_FLARESOLVERR` | FlareSolverr 地址，如 `http://127.0.0.1:8191`（推荐青龙装一个） |
| `OPENORIGIN_SOLVER_TOKEN` | 与 `O站每日任务.py --solver` 的 `SOLVER_TOKEN` 一致；设了之后求解器只受理带 `X-Solver-Token` 的请求（否则 401） |
| `OPENORIGIN_IMPERSONATE` | curl_cffi 指纹，默认 `chrome131` |
| `OPENORIGIN_UA` | 覆盖 User-Agent；粘贴 `cf_clearance` 时必须与签发浏览器一致 |
| `OPENORIGIN_CACHE` | 通行证缓存路径，默认 `data/openorigin_cf.json` |
| `OPENORIGIN_FORCE_REQUESTS` | 设 `1` 强制用 requests（排障用） |

### 常用命令

```bash
# 先定位卡点：打印每个端点的 HTTP 状态 / cf-ray / cf-mitigated
python3 O站每日任务.py --diagnose

# 通过 FlareSolverr 刷新 cf_clearance 并写入缓存
python3 O站每日任务.py --refresh-cf

# 只读核对签到与在线/阅读进度
python3 O站每日任务.py --check-only

# 定时运行（默认 curl_cffi + FlareSolverr）
python3 O站每日任务.py

# 本机有 ego-browser 时，用真实浏览器会话，彻底绕开人机验证
python3 O站每日任务.py --ego
```

### 本机自建求解器（Docker 拉不到镜像时）

`flaresolverr/flaresolverr` 镜像在国内 VPS 常被墙。可直接在**青龙宿主机**上用系统 Chromium 起一个轻量求解器（已并入 `O站每日任务.py --solver`，原 fs_mini.py；按需启动 Chromium、空闲 45 秒自动回收），出口 IP 与青龙一致，`cf_clearance` 才有效：

```bash
# 宿主机 Debian 12
apt-get install -y chromium chromium-driver        # 提供 /usr/bin/chromium、/usr/bin/chromedriver
python3 -m pip install selenium                    # 4.x
# 上传 O站每日任务.py 到 /root/O站每日任务.py 后注册为常驻服务
cat >/etc/systemd/system/flaresolverr-mini.service <<'SVC'
[Unit]
Description=flaresolverr-mini for OpenOrigin
After=network-online.target
Wants=network-online.target
[Service]
Type=simple
User=root
ExecStart=/usr/bin/python3 /root/O站每日任务.py --solver
Restart=always
RestartSec=3
Environment=PORT=8191
Environment=BIND=192.168.32.1
Environment=SOLVER_TOKEN=<32位随机十六进制，python3 -c "import secrets;print(secrets.token_hex(16))">
[Install]
WantedBy=multi-user.target
SVC
systemctl daemon-reload && systemctl enable --now flaresolverr-mini
curl -s http://127.0.0.1:8191/            # {"status":"ok","message":"flaresolverr-mini",...}
```

同时把同一个值写进青龙环境变量 `OPENORIGIN_SOLVER_TOKEN`（脚本请求求解器时带 `X-Solver-Token` 头）。
`O站每日任务.py --solver` 还做了：只允许白名单主机（默认 `openorigin.link`、`tekqart.com`，其余 host 返回 400）、单浏览器锁 + 120 秒挂死自动 `os._exit(2)` 由 systemd 拉起、`_url_ok` 校验 https；首个请求才懒启动 Chromium，空闲 45 秒（`IDLE_TTL` 可调，`<=0` 禁用）自动关闭并清理进程组/cgroup 子进程。

`BIND=192.168.32.1` 只绑到 Docker 网关，公网访问不到 8191。青龙在 Docker 里，访问宿主机用**容器网关 IP**（如 `http://192.168.32.1:8191`），写进环境变量 `OPENORIGIN_FLARESOLVERR`。8191 端口不要映射到公网。

`O站每日任务.py --solver` 用按需启动的单 Chromium + 页面内 `fetch`（AJAX）提交 `/actions/community`：纯 HTTP 客户端的 POST 会被 `cf-mitigated: challenge` 拦，浏览器导航式提交又只回 `unread` 不记经验；只有带 `X-Requested-With: XMLHttpRequest` 的 fetch 才真正入账在线/阅读。每次请求约 3 秒。

主脚本运行前取 `openorigin_daily.lock` 文件锁（`OPENORIGIN_LOCK` 可改路径），另一个实例在跑时直接跳过；deadline 会传进候选贴枚举（不会超时后还翻页）；在线任务每 30 秒打一行 `在线挂机：已 30 秒（00:30），在线 12/60 分钟，阅读 3/10 篇`；结尾打印一行 `运行摘要：在线=60/60 阅读=10/10 耗时=…s 结果=达标`。

等级受限帖（列表页带 `data-restricted-topic` 标记，或帖子页返回站点原生 `HTTP 403` 锁定页「用户等级未达标，无法查看」）会自动跳过并打印 `跳过等级受限帖：…`，不占用阅读进度，也不会中止在线/阅读计时；其余 403（非 Cloudflare 验证、非锁定页）仍按致命错误处理。

日志在青龙 UI 的「日志」页看，文件在 `/ql/data/log/YG224586_QingLong_O站每日任务/<日期时间>.log`。

回归测试（已并入主脚本）：`python3 O站每日任务.py --self-test`（原 test_openorigin.py，业务逻辑），
`python3 O站每日任务.py --it-cf`（原 _it_cf.py：验证→取通行证→重试→缓存复用，真实 curl_cffi 走 socket），
`python3 O站每日任务.py --it-paste`（原 _it_paste.py：直接粘贴 cf_clearance）。

## Tekqart（品技）每日打卡

脚本 `Tekqart每日打卡.py`。站点 `https://www.tekqart.com`（Discuz 天天打卡插件），打卡页
`https://www.tekqart.com/plugin.php?id=zqlj_sign`。站点在 Cloudflare 后面，处理方式和 O站相同：
青龙容器里 `curl_cffi` 伪装 chrome131 直连签到页 HTTP 200、无 `cf-mitigated`；纯 `requests` 仍 403 challenge
（2026-12-14 实测，旧结论「纯 HTTP 无解」已过期）。

### 环境变量

| 变量 | 说明 |
| --- | --- |
| `TEKQART_COOKIE` | 必填，品技论坛登录 Cookie（含 auth、saltkey 等 Cookie，单行） |
| `TEKQART_FLARESOLVERR` | 可选，命中管理型验证时用；填 `http://192.168.32.1:8191`（与 O站共用 `O站每日任务.py --solver`） |
| `TEKQART_SOLVER_TOKEN` | 与 `O站每日任务.py --solver` 的 `SOLVER_TOKEN` 一致（同 `OPENORIGIN_SOLVER_TOKEN`） |
| `TEKQART_IMPERSONATE` | curl_cffi 指纹，默认 `chrome131` |
| `TEKQART_UA` | 覆盖 User-Agent；粘贴 `cf_clearance` 时必须与签发浏览器一致 |
| `TEKQART_CACHE` | 通行证缓存，默认 `data/tekqart_cf.json` |
| `TEKQART_FORCE_REQUESTS` | 设 `1` 强制用 requests（排障用） |

### 常用命令

```bash
python3 Tekqart每日打卡.py --diagnose   # 端点 HTTP 状态 / cf-mitigated / cf-ray
python3 Tekqart每日打卡.py --check       # 只读，不提交
python3 Tekqart每日打卡.py --refresh-cf  # 通过 FlareSolverr 刷新 cf_clearance
python3 Tekqart每日打卡.py               # 正常打卡
```

流程：读打卡页 → 已登录（存在 `action=logout` 链接）且只有一个账号按钮 → 「今日已打卡」直接返回；
「点击打卡」提交该 `sign` 链接一次 → 重新读页确认变成「今日已打卡」；提交断线只回查一次，不重复提交。
匿名页也有「点击打卡」，所以必须用「已登录 + 唯一账号按钮」双重判断。

青龙部署：`/ql/data/scripts/Tekqart每日打卡.py`，cron id 45 `35 8 * * *`；环境变量
`TEKQART_COOKIE`、`TEKQART_FLARESOLVERR`、`TEKQART_SOLVER_TOKEN` 已写入。`O站每日任务.py --solver` 的
`ALLOWED_HOSTS` 默认已加入 `tekqart.com,www.tekqart.com`。回归测试：`python3 Tekqart每日打卡.py --self-test`。

## QQ 音乐签到

在青龙中使用单文件 `QQ音乐签到.py`。定时运行时只需要 Python、网络和有效的账号凭证。

### 首次登录

运行以下命令，用手机 QQ 扫码确认。脚本会输出二维码的保存位置，并保存登录凭证。

```bash
python3 QQ音乐签到.py login
```

也可以在青龙环境变量 `QQMUSIC_CK` 中填写 `uin#qm_keyst` 或 `备注#uin#qm_keyst`，多个账号用换行分隔。脚本在正常执行时尝试自动续期。登录失效后可重新扫码，或更新环境变量。

### 定时任务

```bash
python3 QQ音乐签到.py
```

默认运行已启用的签到和领奖模块，包括金币中心每日任务及定时金币。单独运行金币领奖时，同时选中 `daily_task_claim` 和 `app_task_claim`，后者负责定时金币。日志列出已领、待做、可直接领取和需要进入活动页查看的项目。收听、广告及邀请等需在对应活动中满足条件，脚本按服务端返回的状态领取已达标奖励。

### 乐迷勋章

默认启用 `fan_guard`。脚本逐页读取账号的乐迷勋章，检查每日守护状态，提交后复查。未关注的歌手单独计数。只运行守护可用 `python3 QQ音乐签到.py --only fan_guard`。

用下面的命令同时核对守护和各歌手任务列表。`fan_tasks` 汇总服务端状态，遇到可操作的任务会列出歌手、任务名和按钮。此模块按需开启，每枚勋章需要查询一次。

```bash
python3 QQ音乐签到.py --only fan_guard,fan_tasks --check --no-push
```

### 乐迷任务自动（纯 HTTP）

`fan_auto` 在守护之后进一步自动完成乐迷勋章里**能用接口上报**的每日任务，无需打开 App：

- 分享类（`share_song`/`share_medal`，按总次数补足）、页浏览类（`page_browsed` 等，带各自 `ExtInfoStr`）、日历提醒、AI 角色（`SelectAiRole`）、歌手点赞（`PraiseMedal`，账号级有点赞上限，触发后本次运行自动停止点赞）。
- 完成后重查任务列表，只统计真正变成「已完成」的条数与获得的乐迷值。

默认时间预算 300 秒（`QQMUSIC_FAN_BUDGET` 可改），超时自动收尾，其余勋章下次再跑。实测一轮可完成上百条任务、增加上千乐迷值。

**需在 App 内完成、纯 HTTP 无法代做的**：看广告（`watch_ads_new`）、领勋章/开箱、听歌时长、购买/充值、小游戏、农场、AI 演唱等，脚本会在「其余需 App」中如实计数，不虚报。

```bash
python3 QQ音乐签到.py --only fan_guard,fan_auto
```

### 只读核对

```bash
python3 QQ音乐签到.py --only daily_task_claim,app_task_claim --check --no-push
```

`--check` 查询任务状态和可领项目，`--no-push` 只输出本地日志。

## 小黑盒签到

`小黑盒签到.py` 是从服务器 `/opt/heybox-daily`（Cansiny0320/heybox-daily，MIT）TypeScript 版移植的青龙单文件脚本（原版 2026-12-22 已清理）。复刻原版 `runDaily` 的每日任务：每日签到 + 三个分享任务（分享任意帖子 / 分享游戏详情 / 分享游戏评价）默认全部执行，已完成的自动跳过。

- 配置：环境变量 `HEYBOX_CONFIG_FILE=/ql/data/scripts/data/heybox_config.json`（内容同 `/opt/heybox-daily/private/config.json`，含登录态，权限 600，勿外传）；也可用 `HEYBOX_CONFIG` 传整份 JSON 或其文件路径。`HEYBOX_REWARD_WAIT` 可改签到后等奖励入账的秒数（默认 30）。
- 定时：`15 9 * * *`（青龙 Crontab id 46，命令 `task 小黑盒签到.py`）。原 root crontab 的 `/opt/heybox-daily` 行已删除（原版已清理）。
- 验证：`python3 小黑盒签到.py --check` 只读；`--diagnose` 看签到状态、奖励字段和 H 币流水；`--status-json` 输出给 ZeLink 状态页用的机读 JSON；`--self-test` 跑 12 条离线回归。
- 登录过期：打开 https://zelink.shuilize.cv/heybox-ck（导航页「小黑盒签到」）→「重新登录」→ 按提示输入手机号+短信验证码；成功会自动备份旧配置并同步到 `/opt/qinglong/data/scripts/data/heybox_config.json`，再跑 `--check`。旧的 `heybox-login` 与 `/opt/heybox-daily` 已清理。
- 修复说明：原版只认 `signed_date`，被风控时签到成功但经验、H 币 0 到账仍写「签到完成」。本脚本签到后按 `sign_in_exp` / `sign_in_coin` 核对 `level_info` 经验、H 币余额差（含跨级换算）；30 秒内未到账返回码 2 并提示疑似小黑盒风控（heybox-daily issue #6），不会重复提交。
- 2026-12-23 修复分享上报加密：`cryptography` 的 `CipherContext` 只有 `finalize()`（原移植误写成 Node 风格的 `final()`），且不会自动补位；现按原版 Node `aes-128-cbc` 的默认行为显式做 PKCS#7 填充，离线回归覆盖解密回读。
