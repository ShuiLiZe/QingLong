"""从 QQ 音乐截图读取领奖文字。运行时需要 Tesseract 5、chi_sim 和 eng。"""
from __future__ import annotations

import math
import os
import re
import struct
import subprocess
from collections import defaultdict
from typing import NamedTuple


_ACTIONS = {'立即领取', '领取奖励', '领取', '领奖', '领金币'}
_CONTEXT = ('金币收益', '金币中心', '赚金币', '兑好礼', '兑换好礼', '每日任务', '定时宝箱',
            '金币狂欢节', '看视频领金币', '任务完成', '可领取', '已领', '领取成功', '领奖成功',
            '验证码', '请输入图中彩色字体内容', '请输入验证码的答案', '安全验证', '拖动滑块',
            '操作频繁', '账号异常', '环境异常', '登录', '同意')
_NON_REWARD = ('去完成', '去下载', '提现', '翻倍领取')
_TSV_HEADER = 'level page_num block_num par_num line_num word_num left top width height conf text'.split()


class _Word(NamedTuple):
    text: str
    box: tuple[int, int, int, int]
    confidence: float


def _node(words):
    words = sorted(words, key=lambda w: w.box[0])
    text = ''.join(w.text for w in words)
    # 图标常被识别成 ¥/0 等非汉字。只修饰页面标题，按钮必须保持完整匹配。
    text = re.sub(r'^[^\u4e00-\u9fff]+(?=金币收益)', '', text)
    if (text not in _ACTIONS and text not in {'首页', '金币'} and not any(label in text for label in _CONTEXT)
            and not re.fullmatch(r'(?:下次开启|下次可领|宝箱倒计时)[：:]?[0-9:：分秒小时]+', text)):
        return None
    # 对每个按钮组成词单独验分，避免低可信字被相邻高分文字掩盖。
    floor = 50 if text in _ACTIONS else 30
    confidence = min(w.confidence for w in words)
    if confidence < floor or any(label in text for label in _NON_REWARD):
        return None
    return dict(text=text, desc='', cls='ocr', bounds=_span(words), clickable=False,
                package=None, confidence=confidence, source='ocr')


def _attach_rows(nodes, width, height):
    labels = {n['text'] for n in nodes}
    coin_page = (bool(labels & {'金币中心', '金币收益'})
                 and bool(labels & {'赚金币', '兑好礼', '兑换好礼', '每日任务', '看视频领金币'}))
    rows = [n for n in nodes if re.search(r'任务完成|可领取|定时宝箱', n['text'])]
    for button in nodes:
        if button['text'] not in _ACTIONS:
            continue
        x, y, right_edge, bottom = button['bounds']
        if button['text'] == '领金币':
            # 内嵌金币页与独立金币页的宝箱位置略有差别。
            cx = (x + right_edge) / (2 * width)
            cy = (y + bottom) / (2 * height)
            if coin_page and 0.84 <= cx <= 0.95 and 0.80 <= cy <= 0.89:
                button['row'] = '定时宝箱'
            continue
        matches = []
        for row in rows:
            _, top, right, end = row['bounds']
            overlap = min(bottom, end) - max(y, top)
            h = min(bottom - y, end - top)
            if overlap >= h * 0.6 and 0 <= x - right <= 16 * max(end - top, bottom - y):
                matches.append(row['text'])
        if len(matches) == 1:
            button['row'] = matches[0]


def _span(words):
    return (min(w.box[0] for w in words), min(w.box[1] for w in words),
            max(w.box[2] for w in words), max(w.box[3] for w in words))


def _merge_same_line(clusters):
    """OCR 可能把同一行切成多个行号。同一视觉行、间隔小于一个字宽的片段合并。"""
    merged = []
    for cluster in sorted(clusters, key=lambda c: (_span(c)[1], _span(c)[0])):
        box = _span(cluster)
        height = box[3] - box[1]
        for index, target in enumerate(merged):
            t_box = _span(target)
            t_height = t_box[3] - t_box[1]
            overlap = min(box[3], t_box[3]) - max(box[1], t_box[1])
            gap = max(box[0] - t_box[2], t_box[0] - box[2], 0)
            if overlap >= 0.6 * min(height, t_height) and gap <= 0.8 * min(height, t_height):
                merged[index] = target + cluster
                break
        else:
            merged.append(cluster)
    return merged


def _parse_tsv(tsv, width, height):
    lines = tsv.splitlines()
    if not lines or len(lines) > 4096 or lines[0].lstrip('\ufeff').split('\t') != _TSV_HEADER:
        return []
    groups = defaultdict(list)
    for line in lines[1:]:
        fields = line.split('\t', 11)
        if len(fields) != 12 or fields[0] != '5':
            continue
        try:
            left, top, w, h = map(int, fields[6:10])
            score = float(fields[10])
        except ValueError:
            return []
        if not (0 <= left < left+w <= width and 0 <= top < top+h <= height
                and math.isfinite(score) and 0 <= score <= 100):
            return []
        text = ''.join(fields[11].split())
        if text:
            groups[tuple(fields[1:5])].append(_Word(text, (left, top, left+w, top+h), score))

    clusters = []
    for words in groups.values():
        run = []
        for word in sorted(words, key=lambda w: w.box[0]):
            if run:
                last = run[-1].box
                x, y, _, bottom = word.box
                h = min(last[3] - last[1], bottom - y)
                # 同一 TSV 行可含两栏。按实际字高和间隔拆开按钮与任务标题。
                if x - last[2] > 0.8 * h or min(last[3], bottom) - max(last[1], y) < 0.3 * h:
                    clusters.append(run)
                    run = []
            run.append(word)
        clusters.append(run)
    if len(clusters) > 512:
        return []
    clusters = _merge_same_line(clusters)

    nodes = [node for node in map(_node, clusters) if node]
    _attach_rows(nodes, width, height)
    # 余额卡片把大号整数放在「金币收益」正上方。拒绝邻栏的小数金额和歧义数字。
    headers = [n for n in nodes if n['text'] == '金币收益']
    if len(headers) == 1:
        left, top, right, bottom = headers[0]['bounds']
        char_height = bottom - top
        amounts = []
        for words in clusters:
            value = ''.join(w.text for w in sorted(words, key=lambda w: w.box[0]))
            if not re.fullmatch(r'(?:[0-9]{1,9}|[0-9]{1,3}(?:,[0-9]{3}){1,2})', value):
                continue
            x, y, end, baseline = _span(words)
            if (abs(x - left) <= 2 * char_height and x < right and end > left
                    and 0 <= top - baseline <= 2 * char_height and baseline - y >= char_height
                    and min(w.confidence for w in words) >= 70):
                amounts.append((value, (min(x, left), y, max(right, end), bottom),
                                min(w.confidence for w in words)))
        if len(amounts) == 1:
            # 保留独立标题供页面识别；另给用户界面一条可比较的余额读数。
            value, box, confidence = amounts[0]
            nodes.append(dict(headers[0], text='金币收益：' + value, bounds=box,
                              confidence=min(headers[0]['confidence'], confidence)))
    return sorted(nodes, key=lambda n: (n['bounds'][1], n['bounds'][0]))


def screenshot_nodes(png_bytes: bytes) -> list[dict]:
    """返回原图坐标中的可见节点。OCR 缺失、超时或输出不可用时返回空列表。"""
    if not isinstance(png_bytes, bytes) or not 33 <= len(png_bytes) <= 32 * 1024 * 1024:
        return []
    if not png_bytes.startswith(b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR'):
        return []
    width, height = struct.unpack_from('>II', png_bytes, 16)
    if not width or not height or width * height > 24_000_000:
        return []
    languages = '+'.join(('chi_sim', 'eng'))
    command = [os.environ.get('QQMUSIC_TESSERACT') or 'tesseract', 'stdin', 'stdout',
               '-l', languages, '--psm', '11', 'tsv']
    try:
        result = subprocess.run(command, input=png_bytes, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, timeout=15, check=False)
        # 部分语言包缺失时 Tesseract 可能仅用剩余的语言并返回 0。
        if (result.returncode or b'Failed loading language' in result.stderr
                or not result.stdout or len(result.stdout) > 4 * 1024 * 1024):
            return []
        return _parse_tsv(result.stdout.decode('utf-8'), width, height)
    except (OSError, subprocess.TimeoutExpired, UnicodeDecodeError):
        return []
