#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
new Env('恩山论坛签到');
cron: 1 1 1 1 1
"""

"""
恩山论坛自动签到脚本

功能：
1. 从token.json配置文件读取账号信息
2. 支持多账号管理
3. 自动执行签到并推送通知

Author: ZaiZaiCat
Date: 2025-01-20
"""

import json
import logging
import sys
import time
from typing import Dict, Any, List
from datetime import datetime
from pathlib import Path

# 添加项目根目录到Python路径以导入notification模块
project_root = Path(__file__).parent.parent.parent
sys.path.insert(0, str(project_root))

from notification import send_notification, NotificationSound

# 导入API模块（当前目录）
from api import EnshanAPI

# 重试配置（2026-12-01 重写）
# 背景：签到页 erling_qd-sign_in.html 被阿里云 ESA WAF 拦截，返回滑块页导致拿不到
# formhash，旧版在这里靠"隔 5 分钟重试 6 次"碰运气。现在 formhash 改从未拦截的页面
# 获取、签到请求也不再走该页面，根因已绕开，重试只用来兜网络抖动/WAF 偶发。
MAX_ATTEMPTS = 3              # 总尝试次数（含第一次）
RETRY_INTERVAL_SECONDS = 60   # 两次尝试间隔 60 秒
# 只有这些归因值得重试；cookie 失效重试多少次都没用
RETRYABLE_REASONS = ('waf', 'network', 'http', 'unknown')
RETRYABLE_KEYWORDS = (
    "503", "502", "504", "WAF", "formhash",
    "Timeout", "timed out", "Connection", "连接",
)


def _is_retryable(result: Dict[str, Any]) -> bool:
    """判断这次失败是否值得重试（WAF 拦截 / 网络抖动才重试，cookie 失效不重试）。"""
    reason = result.get('reason')
    if reason:
        return reason in RETRYABLE_REASONS
    error = result.get('error') or ''
    return any(k in error for k in RETRYABLE_KEYWORDS)


# 配置日志
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


class EnshanSignInManager:
    """恩山论坛签到管理器"""

    def __init__(self, config_path: str = None):
        """
        初始化签到管理器

        Args:
            config_path: 配置文件路径，默认为项目根目录下的config/token.json
        """
        if config_path is None:
            config_path = project_root / "config" / "token.json"
        else:
            config_path = Path(config_path)

        self.config_path = config_path
        self.site_name = "恩山论坛"
        self.accounts = []
        self.load_config()

    def load_config(self) -> None:
        """加载配置文件"""
        try:
            logger.info(f"正在读取配置文件: {self.config_path}")
            with open(self.config_path, 'r', encoding='utf-8') as f:
                config = json.load(f)

            # 获取恩山论坛的配置
            enshan_config = config.get('enshan', {})
            self.accounts = enshan_config.get('accounts', [])

            if not self.accounts:
                logger.warning("配置文件中没有找到恩山论坛账号信息")
            else:
                logger.info(f"成功加载 {len(self.accounts)} 个账号配置")

        except FileNotFoundError:
            logger.error(f"配置文件不存在: {self.config_path}")
            raise
        except json.JSONDecodeError as e:
            logger.error(f"配置文件JSON格式错误: {e}")
            raise
        except Exception as e:
            logger.error(f"加载配置文件失败: {e}")
            raise

    def sign_in_single_account(self, account: Dict[str, Any], index: int = 1) -> Dict[str, Any]:
        """
        单个账号签到

        Args:
            account: 账号配置信息
            index: 账号序号（1 起），用于取不到论坛用户名时显示“账号N”

        Returns:
            Dict: 签到结果
        """
        # token.json 里的 name 只是备注（如“真号”），不再对外显示；
        # 显示名优先用签到过程中拿到的论坛真实用户名，取不到就退回“账号N”。
        label = f"账号{index}"
        cookies = account.get('cookies', '')
        formhash = account.get('formhash', '')
        user_agent = account.get('user_agent')

        logger.info(f"开始执行 {label} 的签到...")

        if not cookies:
            error_msg = "cookies为空"
            logger.error(f"{label} {error_msg}")
            return {
                'account_name': label,
                'display_name': label,
                'index': index,
                'success': False,
                'error': error_msg
            }

        try:
            # 创建API实例并执行签到（失败且可重试时隔几分钟再试，最多 MAX_ATTEMPTS 次）
            last_result = None
            for attempt in range(1, MAX_ATTEMPTS + 1):
                try:
                    api = EnshanAPI(cookies, formhash, user_agent)
                    result = api.sign_in()
                except Exception as e:
                    result = {
                        'success': False,
                        'error': f"签到异常: {str(e)}",
                    }
                display = (result.get('username') or '').strip() or label
                result['account_name'] = display
                result['display_name'] = display
                result['index'] = index
                result['attempts'] = attempt
                last_result = result

                if result.get('success'):
                    message = ((result.get('result') or {}).get('message') or '').strip()
                    credit_text = (result.get('credit_text') or '').strip()
                    detail = '，'.join(x for x in (message, credit_text) if x)
                    logger.info(
                        f"账号 [{display}] 签到成功 (第 {attempt} 次尝试)：{detail}"
                    )
                    return result

                error_msg = result.get('error', '未知错误')
                logger.error(f"账号 [{display}] 第 {attempt} 次签到失败: {error_msg}")
                if attempt >= MAX_ATTEMPTS:
                    break
                if not _is_retryable(result):
                    logger.info(f"账号 [{display}] 该错误不可重试，停止尝试")
                    break
                logger.info(
                    f"账号 [{display}] 将在 {RETRY_INTERVAL_SECONDS} 秒后重试 "
                    f"(第 {attempt + 1}/{MAX_ATTEMPTS} 次)..."
                )
                time.sleep(RETRY_INTERVAL_SECONDS)

            return last_result

        except Exception as e:
            error_msg = f"签到异常: {str(e)}"
            logger.error(f"{label} {error_msg}", exc_info=True)
            return {
                'account_name': label,
                'display_name': label,
                'index': index,
                'success': False,
                'error': error_msg
            }

    def sign_in_all_accounts(self) -> List[Dict[str, Any]]:
        """
        所有账号签到

        Returns:
            List[Dict]: 所有账号的签到结果列表
        """
        if not self.accounts:
            logger.warning("没有可签到的账号")
            return []

        results = []
        for i, account in enumerate(self.accounts, 1):
            logger.info(f"\n{'='*60}")
            logger.info(f"正在处理第 {i}/{len(self.accounts)} 个账号")
            logger.info(f"{'='*60}")

            result = self.sign_in_single_account(account, index=i)
            results.append(result)

        return results

    def send_notification(self, results: List[Dict[str, Any]], start_time: datetime, end_time: datetime) -> None:
        """
        发送签到结果通知

        Args:
            results: 签到结果列表
            start_time: 任务开始时间
            end_time: 任务结束时间
        """
        try:
            duration = (end_time - start_time).total_seconds()

            # 统计结果
            total_count = len(results)
            success_count = sum(1 for r in results if r.get('success'))
            failed_count = total_count - success_count

            # 构建通知标题
            if failed_count == 0:
                title = f"{self.site_name}签到成功 ✅"
                sound = NotificationSound.BIRDSONG
            elif success_count == 0:
                title = f"{self.site_name}签到失败 ❌"
                sound = NotificationSound.ALARM
            else:
                title = f"{self.site_name}签到部分成功 ⚠️"
                sound = NotificationSound.BELL

            # 构建通知内容
            content_parts = [f"📊 执行统计:"]

            if success_count > 0:
                content_parts.append(f"✅ 成功: {success_count} 个账号")
            if failed_count > 0:
                content_parts.append(f"❌ 失败: {failed_count} 个账号")

            content_parts.append(f"📈 总计: {total_count} 个账号")
            content_parts.append("")  # 空行

            # 添加详细信息
            content_parts.append("📝 详情:")
            for result in results:
                account_name = (
                    result.get('display_name')
                    or f"账号{result.get('index', '?')}"
                )
                if result.get('success'):
                    api_result = result.get('result', {})

                    message = (api_result.get('message') or '签到成功').strip()
                    # 限制消息长度
                    if len(message) > 80:
                        message = message[:80] + "..."
                    # 积分：当前总积分 + 本次增量（取不到时显示“积分获取失败”）
                    credit_text = (result.get('credit_text') or '').strip()
                    line = f"  ✅ [{account_name}] {message}"
                    if credit_text:
                        line += f"，{credit_text}"
                    content_parts.append(line)
                else:
                    error = result.get('error', '未知错误')
                    # 限制错误消息长度
                    if len(error) > 50:
                        error = error[:50] + "..."
                    content_parts.append(f"  ❌ [{account_name}] {error}")

            # 添加执行信息
            content_parts.append("")  # 空行
            content_parts.append(f"⏱️ 执行耗时: {int(duration)}秒")
            content_parts.append(f"🕐 完成时间: {end_time.strftime('%Y-%m-%d %H:%M:%S')}")

            content = "\n".join(content_parts)

            # 发送通知
            send_notification(
                title=title,
                content=content,
                sound=sound
            )
            logger.info(f"✅ {self.site_name}签到推送发送成功")

        except Exception as e:
            logger.error(f"❌ {self.site_name}推送通知失败: {str(e)}", exc_info=True)


def main():
    """主函数"""
    # 记录开始时间
    start_time = datetime.now()
    print(f"\n{'='*60}")
    print(f"## 恩山论坛签到任务开始")
    print(f"## 开始时间: {start_time.strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"{'='*60}\n")

    logger.info("="*60)
    logger.info(f"恩山论坛签到任务开始执行 - {start_time.strftime('%Y-%m-%d %H:%M:%S')}")
    logger.info("="*60)

    try:
        # 创建签到管理器
        manager = EnshanSignInManager()

        # 执行所有账号签到
        results = manager.sign_in_all_accounts()

        # 记录结束时间
        end_time = datetime.now()
        duration = (end_time - start_time).total_seconds()

        print(f"\n{'='*60}")
        print(f"## 恩山论坛签到任务完成")
        print(f"## 结束时间: {end_time.strftime('%Y-%m-%d %H:%M:%S')}")
        print(f"## 执行耗时: {int(duration)} 秒")
        print(f"{'='*60}\n")

        logger.info("="*60)
        logger.info(f"恩山论坛签到任务执行完成 - {end_time.strftime('%Y-%m-%d %H:%M:%S')}")
        logger.info(f"执行耗时: {int(duration)} 秒")
        logger.info("="*60)

        # 发送推送通知
        if results:
            manager.send_notification(results, start_time, end_time)

        # 统计结果
        total_count = len(results)
        success_count = sum(1 for r in results if r.get('success'))
        failed_count = total_count - success_count

        # 打印总结
        print(f"📊 签到总结:")
        print(f"   ✅ 成功: {success_count} 个账号")
        print(f"   ❌ 失败: {failed_count} 个账号")
        print(f"   📈 总计: {total_count} 个账号\n")

        # 根据结果返回退出码
        if failed_count > 0:
            return 1 if success_count == 0 else 2  # 1=全部失败, 2=部分失败
        return 0  # 全部成功

    except Exception as e:
        end_time = datetime.now()
        duration = (end_time - start_time).total_seconds()

        logger.error(f"签到任务执行异常: {str(e)}", exc_info=True)

        print(f"\n{'='*60}")
        print(f"## ❌ 签到任务执行异常")
        print(f"## 错误信息: {str(e)}")
        print(f"## 结束时间: {end_time.strftime('%Y-%m-%d %H:%M:%S')}")
        print(f"## 执行耗时: {int(duration)} 秒")
        print(f"{'='*60}\n")

        # 发送错误通知
        try:
            send_notification(
                title=f"恩山论坛签到任务异常 ❌",
                content=(
                    f"❌ 任务执行异常\n"
                    f"💬 错误信息: {str(e)}\n"
                    f"⏱️ 执行耗时: {int(duration)}秒\n"
                    f"🕐 完成时间: {end_time.strftime('%Y-%m-%d %H:%M:%S')}"
                ),
                sound=NotificationSound.ALARM
            )
        except:
            pass

        return 1


if __name__ == '__main__':
    exit_code = main()
    sys.exit(exit_code)
