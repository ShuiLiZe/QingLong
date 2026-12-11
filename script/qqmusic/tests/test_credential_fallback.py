# -*- coding: utf-8 -*-
"""凭证回退单测：更新后的配置不能被旧续期缓存遮住；缓存失效要能回退原始 key。

不联网，直接构造缓存文件。
    python3 tests/test_credential_fallback.py
"""

import json
import sys
import tempfile
import time
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from qqmusic_checkin import Account, SilentLog, QMClient  # noqa: E402

UIN = "100000000"
SOURCE = "Q_H_L_SOURCEKEY0000000001"
CACHE = "Q_H_L_CACHEDKEY0000000002"


def write_cache(folder: Path, saved_at: int):
    (folder / "qmkey_{}.txt".format(UIN)).write_text(
        CACHE + "\n" + json.dumps({"refresh_key": "rk", "login_type": "1", "saved_at": saved_at}),
        encoding="utf-8")


def build(folder: Path, with_ck: bool, ck_mtime: float = None):
    if with_ck:
        ck = folder / "ck.txt"
        ck.write_text("{}#{}".format(UIN, SOURCE), encoding="utf-8")
        if ck_mtime is not None:
            import os
            os.utime(ck, (ck_mtime, ck_mtime))
    return QMClient(Account(uin=UIN, key=SOURCE), folder, log=SilentLog())


def case(name, got, want):
    ok = got == want
    print(("✅ " if ok else "❌ ") + "{}：got {}".format(name, got))
    return ok


def main() -> int:
    ok = []
    now = int(time.time())
    with tempfile.TemporaryDirectory() as tmp:
        f = Path(tmp)

        # 1. 配置比缓存新 -> 用配置里的 key
        write_cache(f, now - 1000)
        ok.append(case("ck.txt 更新则用配置 key", build(f, True, now).key, SOURCE))

        # 2. 缓存比配置新 -> 用缓存 key（旧行为不变）
        write_cache(f, now)
        ok.append(case("缓存更新则用缓存 key", build(f, True, now - 1000).key, CACHE))

        # 3. 没有 ck.txt -> 用缓存 key
        write_cache(f, now - 1000)
        ok.append(case("无 ck.txt 用缓存 key", build(f, False).key, CACHE))

        # 4. 缓存 key 失效可回退到原始 key，且只回退一次
        write_cache(f, now)
        client = build(f, True, now - 1000)
        first = client.try_source_credential()
        ok.append(case("回退返回 True", first, True))
        ok.append(case("回退后 key=配置 key", client.key, SOURCE))
        ok.append(case("再回退返回 False", client.try_source_credential(), False))

        # 5. 原始 key 与当前一致时不回退
        write_cache(f, now)
        (f / "ck.txt").unlink(missing_ok=True)
        same = QMClient(Account(uin=UIN, key=CACHE), f, log=SilentLog())
        ok.append(case("key 相同不回退", same.try_source_credential(), False))

    print("\n通过 {}/{}".format(sum(ok), len(ok)))
    return 0 if all(ok) else 1


if __name__ == "__main__":
    sys.exit(main())
