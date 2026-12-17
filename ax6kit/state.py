# -*- coding: utf-8 -*-
"""断点状态机：state/state.json（原子写）+ state/.lock（并发互斥）。

设计要点
- 步骤固定为 s0..s8，前置依赖显式声明；未完成依赖时拒绝执行（FLASH-001）。
- 每一步记录 status / attempts / evidence / last_error；evidence 必须可复核（哈希、分区号、版本…）。
- 只读「设备实测状态」优先：步骤内部先对账（reconcile），对账为已完成则直接 mark_done，
  绝不重复写 flash（见 steps.py 的 s4/s5/s6）。
"""

import json
import os
import time
from typing import Any, Dict, List, Optional

from .errors import KitError

STEPS = [
    ("s0_assets", "校验本地物料（镜像/工具哈希与头部）", []),
    ("s1_stock_ready", "确认原厂 1.0.18 在线（192.168.31.1）", ["s0_assets"]),
    ("s2_ssh_unlocked", "SSH 已解锁且可登录（legacy/run_unlock.py 之后）", ["s1_stock_ready"]),
    ("s3_backup", "备份 mtd/nvram/config 到 backup/", ["s2_ssh_unlocked"]),
    ("s4_initramfs_written", "initramfs 写入非当前启动分区并切换启动槽", ["s3_backup"]),
    ("s5_initramfs_booted", "已进入 initramfs（192.168.1.1，rootfs_type=tmpfs）", ["s4_initramfs_written"]),
    ("s6_sysupgrade_done", "sysupgrade -n 完成（rootfs_type=squashfs, 24.10.8）", ["s5_initramfs_booted"]),
    ("s7_configured", "重配 PPPoE / WiFi / root 口令", ["s6_sysupgrade_done"]),
    ("s8_verified", "连通性验证（WAN/公网/DNS/无线）", ["s7_configured"]),
]
STEP_IDS = [s[0] for s in STEPS]
STEP_DEPS = {s[0]: s[2] for s in STEPS}
STEP_TITLE = {s[0]: s[1] for s in STEPS}


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")


class StateLock:
    """简单的进程互斥锁（O_EXCL 创建）；异常退出遗留的锁需人工/--break-lock 清理。"""

    def __init__(self, path: str):
        self.path = path
        self.fd = None

    def __enter__(self):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        try:
            self.fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(self.fd, json.dumps({"pid": os.getpid(), "ts": _now()}).encode())
        except FileExistsError:
            try:
                with open(self.path, "r", encoding="utf-8") as f:
                    info = f.read()
            except OSError:
                info = ""
            raise KitError("LOCK-001", f"已有另一个 ax6kit 进程在运行（锁文件 {self.path}: {info}）。"
                                        f"确认无进程在跑后可删除该锁文件。")
        return self

    def __exit__(self, *exc):
        if self.fd is not None:
            try:
                os.close(self.fd)
            finally:
                try:
                    os.remove(self.path)
                except OSError:
                    pass
                self.fd = None
        return False


class FlashState:
    def __init__(self, path: str, data: Optional[Dict[str, Any]] = None):
        self.path = path
        if data is None:
            data = self._defaults()
        self.data = data

    # ---------- 构造 / 持久化 ----------
    @staticmethod
    def _defaults() -> Dict[str, Any]:
        now = _now()
        return {
            "schema": 1,
            "created_at": now,
            "updated_at": now,
            "steps": {
                sid: {
                    "status": "pending", "attempts": 0,
                    "started_at": None, "finished_at": None,
                    "evidence": {}, "last_error": None,
                }
                for sid in STEP_IDS
            },
        }

    @classmethod
    def load(cls, path: str) -> "FlashState":
        if not os.path.exists(path):
            st = cls(path)
            st.save()
            return st
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        # 兼容未来新增步骤
        for sid in STEP_IDS:
            data.setdefault("steps", {}).setdefault(sid, {
                "status": "pending", "attempts": 0, "started_at": None,
                "finished_at": None, "evidence": {}, "last_error": None})
        return cls(path, data)

    def save(self):
        self.data["updated_at"] = _now()
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.data, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, self.path)  # 原子替换，断电不会留下半个 JSON

    # ---------- 查询 ----------
    def status(self, step: str) -> str:
        return self.data["steps"][step]["status"]

    def evidence(self, step: str) -> Dict[str, Any]:
        return self.data["steps"][step]["evidence"]

    def unmet_deps(self, step: str) -> List[str]:
        """未完成的依赖（含传递依赖），按流程顺序返回。"""
        closure, stack = set(), list(STEP_DEPS.get(step, []))
        while stack:
            d = stack.pop()
            if d in closure:
                continue
            closure.add(d)
            stack.extend(STEP_DEPS.get(d, []))
        return [sid for sid in STEP_IDS if sid in closure and self.status(sid) != "done"]

    def current_step(self) -> Optional[str]:
        for sid in STEP_IDS:
            if self.status(sid) != "done":
                return sid
        return None

    def summary(self) -> List[Dict[str, Any]]:
        return [{
            "id": sid, "title": STEP_TITLE[sid], "status": self.status(sid),
            "attempts": self.data["steps"][sid]["attempts"],
            "finished_at": self.data["steps"][sid]["finished_at"],
            "last_error": self.data["steps"][sid]["last_error"],
            "evidence": self.data["steps"][sid]["evidence"],
        } for sid in STEP_IDS]

    # ---------- 变更 ----------
    def _assert_transition(self, step: str, allowed_from: List[str], to: str):
        if step not in self.data["steps"]:
            raise ValueError(f"unknown step {step}")
        cur = self.status(step)
        if cur not in allowed_from:
            raise KitError("FLASH-001", f"步骤 {step} 当前状态为 {cur}，不允许转到 {to}")

    def mark_active(self, step: str):
        st = self.data["steps"][step]
        if st["status"] == "done":
            raise KitError("FLASH-001", f"步骤 {step} 已完成；如需重跑请显式 reset-step")
        st["status"] = "active"
        st["attempts"] += 1
        st["started_at"] = _now()
        st["last_error"] = None
        self.save()

    def mark_done(self, step: str, evidence: Optional[Dict[str, Any]] = None):
        st = self.data["steps"][step]
        st["status"] = "done"
        st["finished_at"] = _now()
        st["last_error"] = None
        if evidence:
            st["evidence"].update(evidence)
        self.save()

    def mark_failed(self, step: str, error: Dict[str, Any]):
        st = self.data["steps"][step]
        st["status"] = "failed"
        st["last_error"] = error
        self.save()

    def reset_step(self, step: str, reason: str = ""):
        if step not in self.data["steps"]:
            raise ValueError(f"unknown step {step}")
        st = self.data["steps"][step]
        st["status"] = "pending"
        st["last_error"] = None
        st["evidence"] = {}
        st["started_at"] = None
        st["finished_at"] = None
        self.save()

    def mark_deps_pending_if_skipped(self, step: str):
        """当某步重置时，其下游全部回到 pending（避免下游仍显示 done 而状态矛盾）。"""
        idx = STEP_IDS.index(step)
        for sid in STEP_IDS[idx + 1:]:
            if self.status(sid) == "done":
                self.reset_step(sid, reason="upstream reset")
