# -*- coding: utf-8 -*-
"""本地物料校验（与官方发布清单一致，与历史 MANIFEST.md 对齐）。

任何一项失败 → FLASH-002，禁止刷机（流程目标与官方 openwrt wiki 一致，不改变）。
"""

import hashlib
import os
from typing import Any, Dict, List

from .errors import KitError

INITRAMFS = {
    "rel": "firmware/openwrt-24.10.8-qualcommax-ipq807x-redmi_ax6-initramfs-factory.ubi",
    "size": 14024704,
    "sha256": "8884693025b2e7d88742bf1337738455be9770c9045ac49a401489fe3d0708e0",
    "magic": b"UBI#",
}
SYSUPGRADE = {
    "rel": "firmware/openwrt-24.10.8-qualcommax-ipq807x-redmi_ax6-squashfs-sysupgrade.bin",
    "size": 12738854,
    "sha256": "e2572550abe652dca786a29fdb516e973185c18abfbaf5f09bc298114d36b807",
    "marker": b"sysupgrade-redmi_ax6",
}
STOCK_1018 = {
    "rel": "stock/miwifi_ra69_firmware_45a77_1.0.18.bin",
    "size": 29361084,
    "md5": "148b1ba175a445166990ec1755445a77",
    "magic": b"HDR1",
}

TARGETS = {"initramfs": INITRAMFS, "sysupgrade": SYSUPGRADE, "stock_1.0.18": STOCK_1018}


def _hash(path: str, algo: str) -> str:
    h = hashlib.new(algo)
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def check_one(root: str, spec: Dict[str, Any]) -> Dict[str, Any]:
    path = os.path.join(root, spec["rel"])
    r: Dict[str, Any] = {"file": spec["rel"], "ok": False, "problems": []}
    if not os.path.exists(path):
        r["problems"].append("文件不存在（请按 firmware/README.md 准备镜像）")
        return r
    size = os.path.getsize(path)
    r["size"] = size
    if size != spec["size"]:
        r["problems"].append(f"大小 {size} != {spec['size']}")
    if "sha256" in spec:
        got = _hash(path, "sha256")
        r["sha256"] = got
        if got != spec["sha256"]:
            r["problems"].append(f"SHA256 不符（{got[:16]}…）")
    if "md5" in spec:
        got = _hash(path, "md5")
        r["md5"] = got
        if got != spec["md5"]:
            r["problems"].append(f"MD5 不符（{got}）")
    if "magic" in spec:
        with open(path, "rb") as f:
            head = f.read(4)
        if head != spec["magic"]:
            r["problems"].append(f"头部魔数 {head!r} != {spec['magic']!r}")
    if "marker" in spec:
        with open(path, "rb") as f:
            head = f.read(512)
        if spec["marker"] not in head:
            r["problems"].append(r"包头缺少 sysupgrade-redmi_ax6（疑似错目标）")
    r["ok"] = not r["problems"]
    return r


def verify_assets(root: str) -> List[Dict[str, Any]]:
    return [check_one(root, spec) for spec in TARGETS.values()]


def ensure_assets(root: str) -> Dict[str, Any]:
    results = verify_assets(root)
    bad = [r for r in results if not r["ok"]]
    if bad:
        detail = "; ".join(f"{r['file']}: {', '.join(r['problems'])}" for r in bad)
        raise KitError("FLASH-002", detail,
                       next_action="把正确版本镜像放到 firmware/ 与 stock/，不要改名；重跑 verify。")
    return {"verified": [r["file"] for r in results], "count": len(results)}
