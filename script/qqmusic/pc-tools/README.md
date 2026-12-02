# pc-tools：在 MuMu 模拟器里跑真实行为的辅助脚本

这两个文件**不放青龙、不带 cron 头**，是给本机 Windows 用的：青龙负责签到/领奖，
它们负责只有真机才能产生行为证据的任务（看广告、听歌、收藏、分享）。

## 为什么必须真机

App 的 `TaskActDataReport` 请求里带 `actDataExt.EcpmToken`
（形如 `1,3,30050702,2770213916,<base64>`），由广告 SDK 一次性签发。
纯接口重放同一参数 → `retCode=100023`；换任务重放 → `100018`。
即：**广告/行为任务没有捷径，必须真的把广告看完**。

## 前置

1. MuMu 模拟器（`D:\Program Files\Netease\MuMuPlayer`）+ 已登录 QQ音乐 App。
2. `adb` 用 MuMu 自带的 `nx_main\adb.exe`，设备 `127.0.0.1:16384`。
3. 抓包（可选）：`mitmdump -p 8081 --mode upstream:http://127.0.0.1:7897`，
   设备 `settings put global http_proxy 127.0.0.1:8081`。
   **扫码登录页在 mitmproxy 下会白屏**（TLS 固定），要扫码时先把代理关掉（`:0`）。
4. CA 装法：`/system` 只读且无 `disable-verity`，用 tmpfs 覆盖 + 重启 framework：
   ```sh
   cp -a /system/etc/security/cacerts/. /data/local/tmp/cacerts/
   # 放入 b69ec367.0（mitm CA，文件名 = sha1(subject DER) 前4字节反转）
   mount -t tmpfs tmpfs /system/etc/security/cacerts
   cp -a /data/local/tmp/cacerts/. /system/etc/security/cacerts/
   stop; sleep 2; start        # 必须重启 framework，否则 App 进程看不到新证书
   ```
   模拟器真机重启后要重做一遍（tmpfs 会丢）。

## 用法

```bash
python pc-tools/app_auto.py tree                  # 看当前界面可点节点
python pc-tools/app_auto.py coinads --count 8     # 金币中心看视频 8 轮
python pc-tools/app_auto.py listen --minutes 30   # 静音播放 30 分钟
python pc-tools/app_auto.py fav                   # 收藏后再取消（恢复原状）
python pc-tools/daily_all.py                      # 一条龙：广告 + 听歌 + 收藏 + 领奖
```

`daily_all.py` 会在 Windows 计划任务里每天跑一次（任务名 `QQMusic_AppTasks`，08:20）：

```
schtasks /Query /TN QQMusic_AppTasks
```

## 实测（2026-12-02，账号 POP）

| 项目 | 结果 |
| --- | --- |
| 金币中心看视频 | 单轮 +45 基础、+99 翻倍，3 轮共 **+360 金币**；约 60s/轮 |
| 真实上报 | 抓到 5 条 `TaskActDataReport`，均带 `EcpmToken`，`retCode=0` |
| 广告上限 | 连做 5~7 轮后开始 +0（当日/当小时限流），脚本会自动停 |
| 听歌 | 静音播 1 分钟即把「听歌满 5 分钟得金币」推到 `State=3`（已完成） |
| 收藏 | UI 可直接点，收藏后自动取消 |
| 分享 | 播放页 `发生错误了`、长按菜单无「分享」项 → **未自动化**，需手动或在 App 里修好播放页 |
| 领奖 | `daily_all.py` 末尾调用 `qqmusic_checkin.py --only app_task_claim`，实测 +44 金币 |

## 已知坑

- 控制台默认 cp936，中文全乱码 → 加 `PYTHONIOENCODING=utf-8`。
- 金币中心是 WebView，`uiautomator dump` 只暴露部分文本；关键按钮用坐标兜底
  （900×1600 下「看视频」≈ (744,1300)，弹窗「浏览5秒再领」≈ (450,830)）。
- 广告页是独立 Activity `TMECoreActivity`，点「关闭广告」无效，必须点「点击跳转」后停留 ≥8s。
- 掉登录后只能用扫码登录（模拟器里没装 QQ/微信）。
