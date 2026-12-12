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
