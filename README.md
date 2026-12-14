# QingLong

## 脚本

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

- `QQ音乐签到.py` 每天 08:05 执行，读取 `QQMUSIC_CK` 或 `/ql/data/qqmusic/ck.txt`。用 `--check` 体检。凭证过期时用 `login` 子命令扫码（手机 QQ 确认，自动写回 ck，无需抓包）；Windows 设备工具使用 `device` 和 `device-daily` 子命令，分别支持 `--help`。
  乐迷模块 `fan_auto` 默认在 `fan_guard` 后运行。单独运行用 `python3 QQ音乐签到.py --only fan_auto`，追加 `--check --no-push` 可只查询。每个账号默认有 300 秒处理勋章，可通过 `QQMUSIC_FAN_BUDGET` 调整；设置 `QQMUSIC_MODULES=-fan_auto` 可关闭。
- `O站每日任务.py` 每天 08:15 执行，读取 `OPENORIGIN_COOKIE`。用 `--check-only` 查看进度。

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
| `OPENORIGIN_SOLVER_TOKEN` | 与 `fs_mini.py` 的 `SOLVER_TOKEN` 一致；设了之后求解器只受理带 `X-Solver-Token` 的请求（否则 401） |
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

`flaresolverr/flaresolverr` 镜像在国内 VPS 常被墙。可直接在**青龙宿主机**上用系统 Chromium 起一个轻量求解器 `fs_mini.py`（仓库内），出口 IP 与青龙一致，`cf_clearance` 才有效：

```bash
# 宿主机 Debian 12
apt-get install -y chromium chromium-driver        # 提供 /usr/bin/chromium、/usr/bin/chromedriver
python3 -m pip install selenium                    # 4.x
# 上传 fs_mini.py 到 /root/fs_mini.py 后注册为常驻服务
cat >/etc/systemd/system/flaresolverr-mini.service <<'SVC'
[Unit]
Description=flaresolverr-mini for OpenOrigin
After=network-online.target
Wants=network-online.target
[Service]
Type=simple
User=root
ExecStart=/usr/bin/python3 /root/fs_mini.py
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
`fs_mini.py` 还做了：只允许 `openorigin.link` 主机（其余 host 返回 400）、单浏览器锁 + 120 秒挂死自动 `os._exit(2)` 由 systemd 拉起、`_url_ok` 校验 https。

`BIND=192.168.32.1` 只绑到 Docker 网关，公网访问不到 8191。青龙在 Docker 里，访问宿主机用**容器网关 IP**（如 `http://192.168.32.1:8191`），写进环境变量 `OPENORIGIN_FLARESOLVERR`。8191 端口不要映射到公网。

`fs_mini.py` 用常驻单 Chromium + 页面内 `fetch`（AJAX）提交 `/actions/community`：纯 HTTP 客户端的 POST 会被 `cf-mitigated: challenge` 拦，浏览器导航式提交又只回 `unread` 不记经验；只有带 `X-Requested-With: XMLHttpRequest` 的 fetch 才真正入账在线/阅读。`fs_mini.py` 每请求约 3 秒。

主脚本运行前取 `openorigin_daily.lock` 文件锁（`OPENORIGIN_LOCK` 可改路径），另一个实例在跑时直接跳过；deadline 会传进候选贴枚举（不会超时后还翻页）；在线任务每 30 秒打一行 `在线挂机：已 30 秒（00:30），在线 12/60 分钟，阅读 3/10 篇`；结尾打印一行 `运行摘要：在线=60/60 阅读=10/10 耗时=…s 结果=达标`。

日志在青龙 UI 的「日志」页看，文件在 `/ql/data/log/YG224586_QingLong_O站每日任务/<日期时间>.log`。

回归测试：`python test_openorigin.py`（业务逻辑），`python _it_cf.py`（验证→取通行证→重试→缓存复用，
真实 curl_cffi 走 socket），`python _it_paste.py`（直接粘贴 cf_clearance）。
