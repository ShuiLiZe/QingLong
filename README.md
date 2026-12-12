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

### 青龙调度 QQ 音乐 App 内领奖

在青龙任务环境安装 Android `adb`，并用 `adb devices` 确认已授权的 Android 手机或模拟器显示为 `device`。QQ 音乐需登录领奖账号。青龙在容器中运行时，请从容器内核对设备连接；容器内的 `127.0.0.1` 指向容器自身。

在青龙环境变量中将 `QQMUSIC_ADB_SERIAL` 设为该设备的序列号，将 `QQMUSIC_DEVICE_UIN` 设为设备当前登录的 QQ 号。若 `adb` 不在 PATH，可用 `QQMUSIC_ADB` 指定可执行文件。该绑定只对匹配的签到账号启用设备领奖。切换设备账号后需同步更新绑定。

```bash
# 检查活动页和可见领奖按钮（会导航，不领取）
python3 QQ音乐签到.py device-claim --check
# 可作为青龙定时任务，常规签到默认也包含这个模块
python3 QQ音乐签到.py --only app_task_claim --no-push
```

任务会先尝试接口领取，遇到 `109999` 时在绑定设备上打开官方金币页，点击可确认的领奖按钮，再按活动 ID 和任务 ID 查询服务端。只有复查为已领的任务才计入本轮设备领奖。出现验证码时，在设备上手动完成后重新运行。设备页面仅显示空白 WebView 时，可在脚本同目录放置 `qqmusic_claim_ocr.py` 并安装 Tesseract 5 和 `chi_sim`、`eng` 语言数据，用于离线识别页面按钮。

- `O站每日任务.py` 每天 08:15 执行，读取 `OPENORIGIN_COOKIE`。用 `--check-only` 查看进度。
