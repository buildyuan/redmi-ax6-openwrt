# -*- coding: utf-8 -*-
"""网络状态探测（Windows 10/11）。

解决的问题（本次实战的教训）：
1. 刷机中断后临时用「手机 USB 共享网络」恢复，本机会多出一块 USB/RNDIS 网卡并抢走默认路由；
2. 脚本必须能区分：管理口（接路由器，192.168.1.x / 192.168.31.x）与上行口（USB 共享 / Wi-Fi）；
3. 所有对路由器的请求都应显式绑定管理口源地址（source_address），并检查同网段冲突。

仅依赖标准库 + 系统自带 PowerShell（Get-NetIPAddress / Get-NetRoute / Get-NetAdapter）。
"""

import ipaddress
import json
import socket
import subprocess
import sys
import time
from dataclasses import dataclass, asdict
from typing import Dict, List, Optional

from .errors import KitError

TETHER_PAT = r"(RNDIS|Remote NDIS|iPhone|iPad|Android|USB\s*(Ethernet|Tether|NCM|ECM)|Tether|Mobile Device Ethernet|手机|网络共享|USB 共享)"
STOCK_SUBNET = "192.168.31.0/24"
OPENWRT_SUBNET = "192.168.1.0/24"


@dataclass
class Adapter:
    name: str
    ifindex: int
    ip: str
    prefix: int
    mac: str = ""
    desc: str = ""
    status: str = ""
    gateway: Optional[str] = None
    route_metric: Optional[int] = None
    if_metric: Optional[int] = None
    kind: str = "other"          # management | usb_tether | uplink | other

    def network(self) -> ipaddress.IPv4Network:
        return ipaddress.IPv4Network(f"{self.ip}/{self.prefix}", strict=False)

    def contains(self, ip: str) -> bool:
        return ipaddress.IPv4Address(ip) in self.network()


_PS_SCRIPT = r"""
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$ips = Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue |
       Where-Object { $_.IPAddress -ne '127.0.0.1' -and $_.AddressState -ne 'Duplicate' }
$rts = Get-NetRoute -AddressFamily IPv4 -DestinationPrefix '0.0.0.0/0' -ErrorAction SilentlyContinue
$out = foreach ($a in $ips) {
  $r = $rts | Where-Object { $_.InterfaceIndex -eq $a.InterfaceIndex } | Sort-Object RouteMetric | Select-Object -First 1
  $ad = Get-NetAdapter -InterfaceIndex $a.InterfaceIndex -ErrorAction SilentlyContinue
  [pscustomobject]@{
    name = $a.InterfaceAlias
    ifindex = $a.InterfaceIndex
    ip = $a.IPAddress
    prefix = $a.PrefixLength
    mac = if ($ad) { $ad.MacAddress } else { '' }
    desc = if ($ad) { $ad.InterfaceDescription } else { '' }
    status = if ($ad) { [string]$ad.Status } else { '' }
    gateway = if ($r) { $r.NextHop } else { $null }
    route_metric = if ($r) { [int]$r.RouteMetric } else { $null }
    if_metric = if ($r) { [int]$r.InterfaceMetric } else { $null }
  }
}
$out | ConvertTo-Json -Compress
"""


def _is_windows() -> bool:
    return sys.platform.startswith("win")


def _run_ps() -> List[dict]:
    try:
        p = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", _PS_SCRIPT],
            capture_output=True, timeout=30,
        )
    except FileNotFoundError:
        raise KitError("NET-006", "未找到 powershell，无法自动探测网卡")
    txt = p.stdout.decode("utf-8", errors="replace").strip()
    if not txt:
        return []
    data = json.loads(txt)
    if isinstance(data, dict):
        data = [data]
    return data


def _classify(a: Adapter, targets: List[str]) -> Adapter:
    # 断开的网卡会保留旧 IP（例如刚断开的 WLAN 仍显示 192.168.1.127），不能当作管理口
    if a.status and a.status.lower() != "up":
        if a.gateway:
            pass
        a.kind = "down"
        return a
    text = f"{a.name} {a.desc}"
    import re
    if re.search(TETHER_PAT, text, flags=re.I):
        a.kind = "usb_tether"
        return a
    for t in targets:
        if a.contains(t):
            a.kind = "management"
            return a
    if a.gateway:
        a.kind = "uplink"
        return a
    a.kind = "other"
    return a


def list_adapters(targets: Optional[List[str]] = None) -> List[Adapter]:
    if not _is_windows():
        raise KitError("NET-006", "netprobe.list_adapters 目前只实现 Windows（PowerShell）")
    targets = targets or ["192.168.31.1", "192.168.1.1"]
    res = []
    for d in _run_ps():
        if d.get("ip", "").startswith("169.254."):
            # 未拿到 DHCP 的自动专用地址：仍保留，但不参与管理口判定
            pass
        a = Adapter(
            name=d.get("name") or "", ifindex=int(d.get("ifindex") or 0),
            ip=d.get("ip") or "", prefix=int(d.get("prefix") or 24),
            mac=(d.get("mac") or "").replace("-", ":").lower(),
            desc=d.get("desc") or "", status=d.get("status") or "",
            gateway=d.get("gateway"), route_metric=d.get("route_metric"),
            if_metric=d.get("if_metric"),
        )
        a = _classify(a, targets)
        # A 类自动地址不当作 management
        if a.kind == "management" and a.ip.startswith("169.254."):
            a.kind = "other"
        res.append(a)
    return res


def diagnose(target_ip: str = "192.168.1.1", port: int = 80) -> Dict:
    """输出一份可读的网络体检报告；不抛异常，由调用方决定是否停止。"""
    adapters = list_adapters()
    tether = [a for a in adapters if a.kind == "usb_tether"]
    mgmt = [a for a in adapters if a.kind == "management" and a.contains(target_ip)]
    warnings, errors = [], []

    if not mgmt:
        any_mgmt = [a for a in adapters if a.kind == "management"]
        if any_mgmt:
            errors.append(("NET-001", f"本机有管理网段网卡 {[a.name for a in any_mgmt]}，但目标 {target_ip} 不在其网段内"))
        else:
            errors.append(("NET-001", f"没有任何网卡与目标 {target_ip} 同网段（检查网线/LAN 口/网卡启用状态）"))
    if tether:
        # USB 共享网络是否存在
        warnings.append(("USB-TETHER", f"检测到 USB 共享网络网卡：{[(a.name, a.ip) for a in tether]}（默认路由经由它不影响同网段直连）"))
    for a in adapters:
        if a.kind == "usb_tether" and (a.contains("192.168.1.1") or a.contains("192.168.31.1")):
            errors.append(("NET-005", f"USB 共享网卡 {a.name} 的地址 {a.ip}/{a.prefix} 与路由器管理网段重叠"))
    if mgmt and tether:
        m = mgmt[0]
        if m.gateway and tether and tether[0].gateway and m.gateway == tether[0].gateway:
            warnings.append(("ROUTE", "管理口与 USB 共享口网关相同，可能处于桥接/共享场景"))

    reachable = None
    source_ip = mgmt[0].ip if mgmt else None
    if source_ip:
        try:
            s = socket.create_connection((target_ip, port), timeout=3, source_address=(source_ip, 0))
            s.close()
            reachable = True
        except OSError:
            reachable = False
            errors.append(("NET-002", f"由 {source_ip} 访问 {target_ip}:{port} 超时/被拒"))
    return {
        "target": target_ip, "port": port, "reachable": reachable,
        "source_ip": source_ip, "mgmt": asdict(mgmt[0]) if mgmt else None,
        "usb_tether": [asdict(a) for a in tether],
        "adapters": [asdict(a) for a in adapters],
        "warnings": [{"code": c, "msg": m} for c, m in warnings],
        "errors": [{"code": c, "msg": m} for c, m in errors],
    }


def source_ip_for(target_ip: str) -> Optional[str]:
    """返回与目标同网段的本地接口 IP；没有则 None。"""
    for a in list_adapters([target_ip]):
        if a.kind == "management" and a.contains(target_ip):
            return a.ip
    return None


def probe_tcp(host: str, port: int, timeout: float = 3.0, source_ip: Optional[str] = None) -> bool:
    try:
        s = socket.create_connection((host, port), timeout=timeout,
                                     source_address=(source_ip, 0) if source_ip else None)
        s.close()
        return True
    except OSError:
        return False


def wait_tcp(host: str, port: int, timeout: float = 60.0, interval: float = 2.0,
             source_ip: Optional[str] = None, log=None, what: str = "") -> bool:
    """带退避轮询的端口探测；每 ~10 秒汇报一次，避免日志刷屏。"""
    deadline = time.time() + timeout
    t0 = time.time()
    last_note = 0.0
    attempts = 0
    while time.time() < deadline:
        attempts += 1
        if probe_tcp(host, port, timeout=min(3.0, max(1.0, deadline - time.time())), source_ip=source_ip):
            if log:
                log.info("端口就绪 %s:%s（%s，第 %d 次探测，用时 %.1fs）",
                         host, port, what or "tcp", attempts, time.time() - t0)
            return True
        now = time.time()
        if log and (now - last_note >= 10 or attempts == 1):
            last_note = now
            log.info("等待 %s:%s %s ... 已等 %.0fs / %.0fs（第 %d 次）",
                     host, port, what, now - t0, timeout, attempts)
        time.sleep(interval)
    return False


def wait_closed(host: str, port: int, timeout: float = 30.0, interval: float = 1.0,
                source_ip: Optional[str] = None) -> bool:
    """等待端口先关闭（用于确认重启动作已生效），避免把「尚未重启」误判成「已启动完成」。"""
    deadline = time.time() + timeout
    while time.time() < deadline:
        if not probe_tcp(host, port, timeout=1.0, source_ip=source_ip):
            return True
        time.sleep(interval)
    return False
