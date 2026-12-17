# -*- coding: utf-8 -*-
"""OpenWrt ubus / LuCI JSON-RPC 最小封装。

用途：在「没有可用 SSH 口令」的阶段（刚进 initramfs、刚 sysupgrade -n 完）通过
HTTP ubus 建立会话、读系统信息、必要时设置 root 口令。全程支持绑定源地址。
"""

import json
from typing import Any, Dict, Optional

from . import httpc
from .errors import KitError

UNAUTH_SID = "00000000000000000000000000000000"


def call(host: str, sid: str, obj: str, method: str, params: Optional[Dict[str, Any]] = None,
         timeout: float = 10.0, source_ip: Optional[str] = None) -> Any:
    payload = {
        "jsonrpc": "2.0", "id": 1, "method": "call",
        "params": [sid, obj, method, params or {}],
    }
    st, _, body = httpc.request(
        host, 80, "POST", "/ubus", json.dumps(payload).encode(),
        {"Content-Type": "application/json"}, timeout=timeout, source_ip=source_ip)
    if st != 200:
        raise KitError("NET-004", f"ubus HTTP {st}")
    r = json.loads(body.decode("utf-8", errors="replace"))
    res = r.get("result")
    if not isinstance(res, list) or not res:
        raise KitError("VER-002", f"ubus 返回异常: {r}")
    if res[0] != 0:
        raise KitError("VER-002", f"ubus {obj}.{method} 错误码 {res[0]}: {r}")
    return res[1] if len(res) > 1 else None


def login(host: str, username: str = "root", password: str = "",
          timeout: float = 10.0, source_ip: Optional[str] = None) -> Optional[str]:
    """成功返回 sid，失败返回 None（不抛异常，方便探测阶段逐个口令尝试）。"""
    try:
        res = call(host, UNAUTH_SID, "session", "login",
                   {"username": username, "password": password},
                   timeout=timeout, source_ip=source_ip)
        return res.get("ubus_rpc_session")
    except KitError as e:
        if e.code == "NET-002":
            raise
        return None


def set_root_password(host: str, sid: str, password: str, source_ip: Optional[str] = None):
    call(host, sid, "luci", "setPassword", {"username": "root", "password": password},
         source_ip=source_ip)


def system_board(host: str, sid: str, source_ip: Optional[str] = None) -> Dict[str, Any]:
    return call(host, sid, "system", "board", {}, source_ip=source_ip)


def system_info(host: str, sid: str, source_ip: Optional[str] = None) -> Dict[str, Any]:
    return call(host, sid, "system", "info", {}, source_ip=source_ip)


def session_for_root(host: str, configured_pwd: str, source_ip: Optional[str] = None
                     ) -> tuple:
    """返回 (sid, used_password)。依次尝试：配置口令 → 空口令（刚刷完的默认态）。"""
    for pwd in (configured_pwd, ""):
        sid = login(host, "root", pwd, source_ip=source_ip)
        if sid:
            return sid, pwd
    return None, None
