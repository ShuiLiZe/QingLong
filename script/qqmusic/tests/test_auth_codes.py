# -*- coding: utf-8 -*-
"""鉴权码分类单测：2000 / 1000 必须变成 LoginExpired，业务码不能被误判成掉登录。

不联网：把 QMClient._open 换成返回固定 JSON 的桩。
    python3 tests/test_auth_codes.py
"""

import json
import sys
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):          # Windows 控制台默认 GBK，撑不住 ✅
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from qm_base import Account, SilentLog                     # noqa: E402
from qm_client import LoginExpired, QMClient, QMError      # noqa: E402


def make_client(payload_text: str, retry: int = 0):
    client = QMClient(Account(uin="100000000", key="Q_H_L_STUB"),
                      Path("./_stub_cache"), log=SilentLog(), retry=retry)
    calls = []

    def fake_open(url, data, headers, tag):
        calls.append((url, tag))
        return payload_text

    client._open = fake_open                                # type: ignore[assignment]
    return client, calls


def expect(name: str, fn, want_exc, want_code=None):
    try:
        fn()
    except want_exc as exc:                                  # noqa: PERF203
        code = getattr(exc, "code", None)
        if want_code is not None and code != want_code:
            print("❌ {}：期望 code={}，实得 {}".format(name, want_code, code))
            return False
        print("✅ {}：{}（code={}）".format(name, type(exc).__name__, code))
        return True
    except Exception as exc:                                 # noqa: BLE001
        print("❌ {}：抛了 {}，期望 {}".format(name, type(exc).__name__, want_exc.__name__))
        return False
    print("❌ {}：没抛异常，期望 {}".format(name, want_exc.__name__))
    return False


def main() -> int:
    ok = []

    # 1. 外层 2000
    client, _ = make_client(json.dumps({"code": 2000, "req_0": {}}))
    ok.append(expect("外层 code=2000",
                     lambda: client.signed("m", "x"), LoginExpired, 2000))

    # 2. 内层 2000
    client, _ = make_client(json.dumps({"code": 0, "req_0": {"code": 2000}}))
    ok.append(expect("内层 code=2000",
                     lambda: client.signed("m", "x"), LoginExpired, 2000))

    # 3. 内层 1000（凭证本身不合法）
    client, _ = make_client(json.dumps({"code": 0, "req_0": {"code": 1000}}))
    ok.append(expect("内层 code=1000 判凭证无效",
                     lambda: client.signed("m", "x"), LoginExpired, 1000))

    # 4. 业务码不是鉴权问题：不能抛 LoginExpired，只能是 QMError
    client, _ = make_client(json.dumps({"code": 0, "req_0": {"code": 20019}}))
    ok.append(expect("内层业务码 20019 不当成掉登录",
                     lambda: client.signed("m", "x"), QMError))

    # 5. 正常回包直接返回节点
    client, _ = make_client(json.dumps({"code": 0, "req_0": {"code": 0, "data": {"v": 1}}}))
    node = client.signed("m", "x")
    good = node.get("data", {}).get("v") == 1
    print("✅ 正常回包返回 req_0 节点" if good else "❌ 正常回包解析失败")
    ok.append(good)

    # 6. multi 全节点 1000 → 判凭证无效
    client, _ = make_client(json.dumps({"code": 0,
                                        "req_0": {"code": 1000},
                                        "req_1": {"code": 1000}}))
    ok.append(expect("multi 全节点 1000",
                     lambda: client.multi([("req_0", "m", "a", {}),
                                           ("req_1", "m", "b", {})], channel="app"),
                     LoginExpired, 1000))

    # 7. multi 部分失败不算掉登录（交给调用方逐项判断）
    client, _ = make_client(json.dumps({"code": 0,
                                        "req_0": {"code": 1000},
                                        "req_1": {"code": 0, "data": {"ok": 1}}}))
    try:
        nodes = client.multi([("req_0", "m", "a", {}), ("req_1", "m", "b", {})],
                             channel="app")
        partial_ok = nodes["req_1"].get("data", {}).get("ok") == 1
    except LoginExpired:
        partial_ok = False
    print("✅ multi 部分失败不误判" if partial_ok else "❌ multi 部分失败被当成掉登录")
    ok.append(partial_ok)

    print("\n通过 {}/{}".format(sum(ok), len(ok)))
    return 0 if all(ok) else 1


if __name__ == "__main__":
    sys.exit(main())
