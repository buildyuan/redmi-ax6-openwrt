# -*- coding: utf-8 -*-
"""刷机流程步骤（与原流程完全一致，只是加了门禁 / 对账 / 重试 / 校验）。

流程（不改目标与顺序）：
  s0 物料校验 → s1 原厂 1.0.18 在线 → s2 SSH 解锁 → s3 备份
  → s4 写 initramfs 到非当前分区 + 切启动槽 → s5 重启进 initramfs(192.168.1.1)
  → s6 上传并 sysupgrade -n → s7 重配 PPPoE/WiFi/root 口令 → s8 连通性验证

关键安全约束：
  * s4 执行前先探测 192.168.1.1：若已是 OpenWrt（initramfs 或 squashfs）则直接对账完成，绝不二次 ubiformat。
  * s6 执行前先用 ubus 读 rootfs_type：若是 squashfs 且版本正确则对账完成，绝不二次 sysupgrade。
  * 每一步的「依赖未完成」都会被 FLASH-001 拒绝。
"""

import json
import re
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Optional

from . import httpc, netprobe, sshx, ubus, verify
from .errors import KitError
from .logx import EventLog, mask
from .state import FlashState, STEP_IDS, STEP_TITLE

SAFE_TOKEN = re.compile(r"^[A-Za-z0-9._\-]+$")


@dataclass
class Ctx:
    root: str
    cfg: Dict[str, Any]
    secrets: Dict[str, Any]
    state: FlashState
    log: Any
    events: EventLog
    dry_run: bool = False
    _src_cache: Dict[str, Optional[str]] = field(default_factory=dict)

    def src(self, target: str) -> str:
        if target not in self._src_cache:
            self._src_cache[target] = netprobe.source_ip_for(target)
        ip = self._src_cache[target]
        if not ip:
            raise KitError("NET-001", f"没有网卡与 {target} 同网段（当前网卡："
                                      f"{[(a.name, a.ip) for a in netprobe.list_adapters()]}）")
        return ip

    @property
    def stock_ip(self) -> str:
        return self.cfg["stock_ip"]

    @property
    def ow_ip(self) -> str:
        return self.cfg["openwrt_ip"]

    def asset(self, rel: str) -> str:
        import os
        return os.path.join(self.root, rel)


# --------------------------------------------------------------------------- #
# 基础断言
# --------------------------------------------------------------------------- #
def _expect(cond: bool, code: str, detail: str):
    if not cond:
        raise KitError(code, detail)


def _check_no_placeholder(cfg: Dict[str, Any], secrets: Dict[str, Any]):
    def walk(v, path=""):
        if isinstance(v, dict):
            for k, vv in v.items():
                walk(vv, f"{path}.{k}" if path else k)
        elif isinstance(v, str) and ("change-me" in v or v.strip() == ""):
            raise KitError("CFG-001", f"配置项 {path} 仍为空或占位符（change-me）")
    walk(cfg, "config")
    walk(secrets, "secrets")


def _need_token(value: str, name: str):
    _expect(bool(SAFE_TOKEN.match(value or "")), "CFG-001",
            f"{name} 含非法字符（只允许字母数字 . _ -），拒绝拼进 shell 命令")


# --------------------------------------------------------------------------- #
# 设备探测
# --------------------------------------------------------------------------- #
def _stock_init_info(ctx: Ctx) -> Dict[str, Any]:
    src = ctx.src(ctx.stock_ip)
    st, _, body = httpc.request(ctx.stock_ip, 80, "GET",
                                "/cgi-bin/luci/api/xqsystem/init_info", timeout=8, source_ip=src)
    if st != 200:
        raise KitError("NET-004", f"init_info HTTP {st}")
    try:
        return json.loads(body.decode("utf-8", errors="replace"))
    except json.JSONDecodeError as e:
        raise KitError("VER-002", f"init_info 非 JSON: {e}; body[:100]={body[:100]!r}")


def _openwrt_board(ctx: Ctx, host: str) -> Optional[Dict[str, Any]]:
    """探测 host 是否为 OpenWrt（initramfs 或 squashfs）；是则返回 system board，否则 None。"""
    try:
        src = netprobe.source_ip_for(host)
        if not src:
            return None
        sid, used = ubus.session_for_root(host, ctx.cfg["openwrt_root_password"], source_ip=src)
        if not sid:
            return None
        board = ubus.system_board(host, sid, source_ip=src)
        board["_sid"] = sid
        board["_used_empty_pwd"] = (used == "")
        return board
    except KitError as e:
        if e.code == "NET-002":
            return None
        ctx.log.debug("board 探测未得到结果：%s", e)
        return None


def _ensure_openwrt_root_pwd(ctx: Ctx, host: str) -> Dict[str, Any]:
    """保证 root 口令为配置值：若仍是空口令（刚刷完），通过 ubus 设置。返回 board。"""
    src = netprobe.source_ip_for(host)
    _expect(bool(src), "NET-001", f"没有网卡与 {host} 同网段")
    sid, used = ubus.session_for_root(host, ctx.cfg["openwrt_root_password"], source_ip=src)
    if not sid:
        raise KitError("VER-002", f"{host} ubus 登录失败（配置口令与空口令均被拒绝）")
    board = ubus.system_board(host, sid, source_ip=src)
    if used == "":
        ctx.log.info("检测到 root 仍为空口令，正在通过 ubus 设置配置口令 ...")
        ubus.set_root_password(host, sid, ctx.cfg["openwrt_root_password"], source_ip=src)
        # 复验：用新口令重新登录
        sid2 = ubus.login(host, "root", ctx.cfg["openwrt_root_password"], source_ip=src)
        _expect(bool(sid2), "VER-002", "设置 root 口令后无法用新口令登录")
        board = ubus.system_board(host, sid2, source_ip=src)
        board["_pwd_set_now"] = True
    board["_sid"] = sid or ""
    return board


def _board_with_wait(ctx: Ctx, host: str, timeout: float, interval: float = 3.0,
                     log_every: float = 10.0) -> Optional[Dict[str, Any]]:
    deadline = time.time() + timeout
    last_note = 0.0
    t0 = time.time()
    while time.time() < deadline:
        b = _openwrt_board(ctx, host)
        if b:
            ctx.log.info("OpenWrt 在线 %s rootfs_type=%s（等了 %.0fs）", host,
                         b.get("rootfs_type"), time.time() - t0)
            return b
        now = time.time()
        if now - last_note >= log_every:
            last_note = now
            ctx.log.info("等待 OpenWrt 在 %s 出现 ... 已等 %.0fs / %.0fs", host, now - t0, timeout)
        time.sleep(interval)
    return None


# --------------------------------------------------------------------------- #
# 各步骤
# --------------------------------------------------------------------------- #
def s0_assets(ctx: Ctx) -> Dict[str, Any]:
    _check_no_placeholder(ctx.cfg, ctx.secrets)
    _need_token(ctx.secrets.get("pppoe_user", ""), "secrets.pppoe_user")
    _need_token(ctx.secrets.get("pppoe_password", ""), "secrets.pppoe_password")
    _need_token(ctx.cfg["wifi"]["key"], "config.wifi.key")
    ev = verify.ensure_assets(ctx.root)
    ctx.log.info("物料校验全部通过：%d 个文件", ev["count"])
    return ev


def s1_stock_ready(ctx: Ctx) -> Dict[str, Any]:
    src = ctx.src(ctx.stock_ip)
    ok = netprobe.wait_tcp(ctx.stock_ip, 80, timeout=float(ctx.cfg["timeouts"]["probe_s"]),
                           source_ip=src, log=ctx.log, what="原厂后台")
    _expect(ok, "NET-002", f"{ctx.stock_ip}:80 在超时内不可达（网线接到 LAN 口了吗？本机地址应为 192.168.31.x）")
    info = _stock_init_info(ctx)
    model = str(info.get("model", ""))
    hw = str(info.get("hardware", ""))
    ver = str(info.get("romversion") or info.get("version") or "")
    _expect("ra69" in model.lower() or hw.upper() == "RA69", "VER-001",
            f"型号不符：model={model!r} hardware={hw!r}（期望 xiaomi.router.ra69 / RA69）")
    _expect(ver == ctx.cfg.get("stock_version", "1.0.18"), "VER-001",
            f"当前固件 {ver!r} != {ctx.cfg.get('stock_version', '1.0.18')!r}；请先按 RUNBOOK 第 2 节降级")
    return {"model": model, "hardware": hw, "romversion": ver, "ip": ctx.stock_ip}


def s2_ssh_unlocked(ctx: Ctx) -> Dict[str, Any]:
    src = ctx.src(ctx.stock_ip)
    if not netprobe.probe_tcp(ctx.stock_ip, 22, source_ip=src):
        raise KitError("UNLOCK-001", f"{ctx.stock_ip}:22 未开放（尚未解锁）")
    try:
        c = sshx.connect(ctx.stock_ip, user="root", password=ctx.secrets["stock_ssh_password"],
                         source_ip=src, log=ctx.log, retries=2)
    except KitError as e:
        if e.code == "SSH-001":
            raise KitError("UNLOCK-001", "22 已开放但口令被拒；确认 secrets.stock_ssh_password（SN 派生）")
        raise
    try:
        rc, out, _ = sshx.run(c, "uname -v | head -1; cat /proc/xiaoqiang/model 2>/dev/null; nvram get flag_boot_rootfs")
        ctx.log.info("SSH 登录成功：%s", out.strip().replace("\n", " | "))
        return {"ssh": "ok", "host": ctx.stock_ip, "probe": out.strip()[:200]}
    finally:
        c.close()


def s3_backup(ctx: Ctx) -> Dict[str, Any]:
    src = ctx.src(ctx.stock_ip)
    c = sshx.connect(ctx.stock_ip, user="root", password=ctx.secrets["stock_ssh_password"],
                     source_ip=src, log=ctx.log, retries=3)
    try:
        sshx.run(c, "mkdir -p /tmp/ax6bak && cat /proc/mtd > /tmp/ax6bak/mtd.txt && "
                    "nvram show > /tmp/ax6bak/nvram.txt 2>/dev/null; "
                    "tar czf /tmp/ax6bak/cfg.tgz /etc/config /data 2>/dev/null; ls -la /tmp/ax6bak")
        files = {}
        for name in ("mtd.txt", "nvram.txt", "cfg.tgz"):
            local = f"{ctx.root}/backup/ssh/{name}"
            import os
            if os.path.exists(local) and os.path.getsize(local) > 0:
                ctx.log.info("备份已存在，跳过下载：%s", local)
            else:
                n = sshx.get(c, f"/tmp/ax6bak/{name}", local)
                ctx.log.info("下载备份 %s（%d bytes）", local, n)
            files[name] = os.path.getsize(local)
        return {"files": files, "dir": f"{ctx.root}/backup/ssh"}
    finally:
        c.close()


def s4_initramfs_written(ctx: Ctx) -> Dict[str, Any]:
    # ---------- 对账优先：已是 OpenWrt 就不写 flash ----------
    b = _openwrt_board(ctx, ctx.ow_ip)
    if b:
        ctx.log.warning("对账：%s 已是 OpenWrt（rootfs_type=%s），跳过 initramfs 写入（不会重复刷写）",
                        ctx.ow_ip, b.get("rootfs_type"))
        return {"reconciled": True, "reason": "device already runs OpenWrt",
                "rootfs_type": b.get("rootfs_type"), "release": (b.get("release") or {}).get("version")}
    if not netprobe.probe_tcp(ctx.ow_ip, 80, source_ip=netprobe.source_ip_for(ctx.ow_ip) or None):
        pass  # 正常：原厂阶段 192.168.1.1 不应有 OpenWrt

    src = ctx.src(ctx.stock_ip)
    c = sshx.connect(ctx.stock_ip, user="root", password=ctx.secrets["stock_ssh_password"],
                     source_ip=src, log=ctx.log, retries=3)
    try:
        rc, out, _ = sshx.run(c, "nvram get flag_boot_rootfs")
        cur = out.strip()
        _expect(cur in ("0", "1"), "FLASH-003", f"flag_boot_rootfs 读取异常：{out!r}")
        rc, mtd_out, _ = sshx.run(c, "cat /proc/mtd")
        parts = {}
        for m in re.finditer(r"mtd(\d+):\s+([0-9a-fA-F]+)\s+[0-9a-fA-F]+\s+\"([^\"]+)\"", mtd_out):
            parts[m.group(3)] = (int(m.group(1)), int(m.group(2), 16))
        cand = [n for n in ("rootfs", "rootfs_1") if n in parts]
        _expect(len(cand) == 2, "FLASH-003",
                f"期望同时存在 rootfs 与 rootfs_1 两个分区，实际 /proc/mtd 只有 {cand}；"
                f"禁止猜测分区写入（改为人工核对 /proc/mtd 与设备接线）")
        target = "rootfs" if cur == "1" else "rootfs_1"
        target_flag = 0 if target == "rootfs" else 1
        idx, size = parts[target]
        _expect(size >= 0x4000000, "FLASH-003", f"{target} (mtd{idx}) 大小 0x{size:x} 异常")

        img = ctx.asset(verify.INITRAMFS["rel"])
        sha = sshx.put(c, img, "/tmp/ow-init.ubi", log=ctx.log)
        ctx.log.info("ubiformat /dev/mtd%d (%s, %.1f MB) 写入中 ...", idx, target, len(open(img, "rb").read()) / 1048576)
        rc, out, err = sshx.run(c, f"ubiformat /dev/mtd{idx} -y -f /tmp/ow-init.ubi 2>&1 | tail -n 4", timeout=300)
        ctx.log.info("ubiformat 输出末尾：%s", (out or err).strip().replace("\n", " | "))
        _expect(rc == 0, "INT-001", f"ubiformat 退出码 {rc}：{(out + err)[-300:]}")

        sshx.run(c, f"nvram set flag_boot_rootfs={target_flag}; nvram set flag_last_success={target_flag}; nvram commit; sync")
        rc, chk, _ = sshx.run(c, "nvram get flag_boot_rootfs; nvram get flag_last_success")
        vals = chk.split()
        _expect(vals[:2] == [str(target_flag), str(target_flag)], "FLASH-003",
                f"启动槽写入后回读不一致：{chk!r}（期望 {target_flag} {target_flag}）")
        ctx.log.info("启动槽已切到 %s（mtd%d，flag_boot_rootfs=%d），开始重启", target, idx, target_flag)
        sshx.reboot(c)
        return {"mtd": idx, "partition": target, "prev_flag": cur, "new_flag": target_flag,
                "size_hex": hex(size), "initramfs_sha256": sha}
    finally:
        try:
            c.close()
        except Exception:
            pass


def s5_initramfs_booted(ctx: Ctx) -> Dict[str, Any]:
    host = ctx.ow_ip
    timeout = float(ctx.cfg["timeouts"]["reboot_wait_s"])
    b = _board_with_wait(ctx, host, timeout)
    _expect(b is not None, "NET-002",
            f"等待 {timeout:.0f}s 后 {host} 仍未出现 OpenWrt（检查网线/网卡是否拿到 192.168.1.x；"
            f"若仍能访问 192.168.31.1 说明启动槽切换未生效）")
    rtype = b.get("rootfs_type")
    rel = b.get("release") or {}
    if rtype == "squashfs":
        _ensure_openwrt_root_pwd(ctx, host)
        ctx.log.warning("对账：当前已是 squashfs（%s），说明 s6 实际已完成，s5 按已完成记录",
                        rel.get("version"))
        return {"reconciled": True, "rootfs_type": rtype, "version": rel.get("version"),
                "revision": rel.get("revision")}
    _expect(rtype == "tmpfs", "FLASH-004", f"rootfs_type={rtype!r} 非预期（期望 tmpfs）")
    _ensure_openwrt_root_pwd(ctx, host)
    ok = netprobe.wait_tcp(host, 22, timeout=30, source_ip=netprobe.source_ip_for(host), log=ctx.log, what="initramfs ssh")
    _expect(ok, "SSH-002", "initramfs 的 22 端口 30s 内未就绪")
    c = sshx.connect(host, user="root", password=ctx.cfg["openwrt_root_password"],
                     source_ip=netprobe.source_ip_for(host), log=ctx.log, retries=3)
    try:
        rc, out, _ = sshx.run(c, "cat /etc/openwrt_release | head -4; cat /proc/sys/kernel/hostname")
        ctx.log.info("initramfs 校验：%s", out.strip().replace("\n", " | ")[:200])
    finally:
        c.close()
    return {"rootfs_type": "tmpfs", "version": rel.get("version"), "revision": rel.get("revision"),
            "hostname": b.get("hostname")}


def s6_sysupgrade_done(ctx: Ctx) -> Dict[str, Any]:
    host = ctx.ow_ip
    want_ver = ctx.cfg.get("openwrt_version", "24.10.8")
    b = _board_with_wait(ctx, host, float(ctx.cfg["timeouts"]["reboot_wait_s"]))
    _expect(b is not None, "NET-002", f"{host} 不可达，无法确认 OpenWrt 状态")
    if b.get("rootfs_type") == "squashfs":
        rel = b.get("release") or {}
        _expect(rel.get("version") == want_ver, "VER-001",
                f"已是 squashfs 但版本 {rel.get('version')} != {want_ver}")
        _ensure_openwrt_root_pwd(ctx, host)
        ctx.log.warning("对账：已是 squashfs %s（r%s），跳过 sysupgrade（不会重复刷写）",
                        rel.get("version"), str(rel.get("revision"))[:8])
        return {"reconciled": True, "rootfs_type": "squashfs", "version": rel.get("version"),
                "revision": rel.get("revision")}

    # 仍为 tmpfs：走正常 sysupgrade -n
    src = netprobe.source_ip_for(host)
    c = sshx.connect(host, user="root", password=ctx.cfg["openwrt_root_password"],
                     source_ip=src, log=ctx.log, retries=3)
    t0 = time.time()
    try:
        img = ctx.asset(verify.SYSUPGRADE["rel"])
        sha = sshx.put(c, img, "/tmp/sysupgrade.bin", log=ctx.log)
        rc, out, err = sshx.run(c, "sysupgrade -T /tmp/sysupgrade.bin 2>&1; echo RC=$?")
        m = re.search(r"RC=(\d+)", out + err)
        _expect(m is not None and m.group(1) == "0", "FLASH-005",
                f"sysupgrade -T 未通过：{(out + err)[-300:]}")
        ctx.log.info("sysupgrade -T 通过（sha256=%s），启动 sysupgrade -n ...", sha[:12])
        ch = c.get_transport().open_session()
        ch.exec_command("sysupgrade -n /tmp/sysupgrade.bin > /tmp/sysup.log 2>&1 &")
        time.sleep(2)
        ch.close()
    finally:
        try:
            c.close()
        except Exception:
            pass

    # 先观察原 tmpfs 掉线（最多 30s，掉线早晚都接受），再等 squashfs 出现
    src = netprobe.source_ip_for(host)
    netprobe.wait_closed(host, 80, timeout=30, source_ip=src)
    ctx.log.info("已发出 sysupgrade -n，等待设备以 squashfs 重启（最长 %.0fs）...",
                 float(ctx.cfg["timeouts"]["sysupgrade_wait_s"]))
    deadline = time.time() + float(ctx.cfg["timeouts"]["sysupgrade_wait_s"])
    got = None
    last_note = 0.0
    while time.time() < deadline:
        bb = _openwrt_board(ctx, host)
        if bb and bb.get("rootfs_type") == "squashfs":
            got = bb
            break
        now = time.time()
        if now - last_note >= 10:
            last_note = now
            ctx.log.info("  ... 已等 %.0fs，当前 rootfs_type=%s", now - t0,
                         bb.get("rootfs_type") if bb else "离线")
        time.sleep(3)
    _expect(got is not None, "NET-002",
            f"sysupgrade 后 {ctx.cfg['timeouts']['sysupgrade_wait_s']}s 内未观察到 squashfs 启动；"
            f"设备可能仍在重启，稍后执行 `python -m ax6kit next` 会按实测对账继续")
    _ensure_openwrt_root_pwd(ctx, host)
    rel = got.get("release") or {}
    _expect(rel.get("version") == want_ver, "VER-001",
            f"启动的版本 {rel.get('version')} != {want_ver}")
    ctx.log.info("sysupgrade 完成：OpenWrt %s r%s，耗时 %.0fs",
                 rel.get("version"), str(rel.get("revision"))[:8], time.time() - t0)
    return {"rootfs_type": "squashfs", "version": rel.get("version"),
            "revision": rel.get("revision"), "sha256": sha, "elapsed_s": int(time.time() - t0)}


def _apply_openwrt_config(ctx: Ctx, c) -> None:
    cfg, sec = ctx.cfg, ctx.secrets
    wifi = cfg["wifi"]
    wan = cfg["wan"]
    pwd = cfg["openwrt_root_password"]
    cmds = [
        "uci set network.wan.proto='pppoe'",
        f"uci set network.wan.username='{sec['pppoe_user']}'",
        f"uci set network.wan.password='{sec['pppoe_password']}'",
        f"uci set network.wan.mtu='{int(wan.get('mtu', 1480))}'",
        "uci set network.wan.ipv6='auto'",
        "uci delete network.wan6 2>/dev/null",
        "uci set network.wan_mac=device",
        "uci set network.wan_mac.name='wan'",
        f"uci set network.wan_mac.macaddr='{wan['macaddr']}'",
        f"uci set wireless.radio0.country='{wifi.get('country', 'CN')}'",
        f"uci set wireless.radio0.channel='{int(wifi['radio0']['channel'])}'",
        f"uci set wireless.radio0.htmode='{wifi['radio0']['htmode']}'",
        "uci set wireless.radio0.disabled='0'",
        f"uci set wireless.default_radio0.ssid='{wifi['ssid']}'",
        "uci set wireless.default_radio0.encryption='psk2'",
        f"uci set wireless.default_radio0.key='{wifi['key']}'",
        f"uci set wireless.radio1.country='{wifi.get('country', 'CN')}'",
        f"uci set wireless.radio1.channel='{int(wifi['radio1']['channel'])}'",
        f"uci set wireless.radio1.htmode='{wifi['radio1']['htmode']}'",
        "uci set wireless.radio1.disabled='0'",
        f"uci set wireless.default_radio1.ssid='{wifi['ssid']}'",
        "uci set wireless.default_radio1.encryption='psk2'",
        f"uci set wireless.default_radio1.key='{wifi['key']}'",
        "uci set firewall.@defaults[0].flow_offloading='1'",
        "uci set firewall.@defaults[0].flow_offloading_hw='0'",
        f"uci set system.@system[0].hostname='{cfg.get('hostname', 'OpenWrt')}'",
        "uci commit",
    ]
    for cmd in cmds:
        rc, out, err = sshx.run(c, cmd)
        if rc != 0 and "uci: Entry not found" not in (out + err):
            ctx.log.debug("uci 命令 rc=%d: %s | %s | %s", rc, cmd, out.strip(), err.strip())


def _wait_wan_up(ctx: Ctx, c, timeout: float) -> Dict[str, Any]:
    deadline = time.time() + timeout
    last_note = 0.0
    t0 = time.time()
    while time.time() < deadline:
        rc, out, _ = sshx.run(c, "ifstatus wan 2>/dev/null")
        try:
            st = json.loads(out)
        except json.JSONDecodeError:
            st = {}
        if st.get("up"):
            return st
        now = time.time()
        if now - last_note >= 10:
            last_note = now
            ctx.log.info("等待 WAN 拨号成功 ... 已等 %.0fs（up=%s）", now - t0, st.get("up"))
        time.sleep(3)
    raise KitError("WAN-001", f"{timeout:.0f}s 内 ifstatus wan 未 up；"
                               f"检查光猫到 AX6 WAN 口的网线、PPPoE 账密与 WAN MAC")


def s7_configured(ctx: Ctx) -> Dict[str, Any]:
    host = ctx.ow_ip
    src = netprobe.source_ip_for(host)
    c = sshx.connect(host, user="root", password=ctx.cfg["openwrt_root_password"],
                     source_ip=src, log=ctx.log, retries=3)
    try:
        rc, out, _ = sshx.run(c, "uci get network.wan.proto 2>/dev/null; "
                                 "uci get network.wan.username 2>/dev/null; "
                                 "uci get wireless.default_radio0.ssid 2>/dev/null")
        lines = [x.strip() for x in out.strip().splitlines()]
        already = (len(lines) >= 3 and lines[0] == "pppoe"
                   and lines[1] == ctx.secrets["pppoe_user"]
                   and lines[2] == ctx.cfg["wifi"]["ssid"])
        if already:
            ctx.log.info("配置已存在（PPPoE 账号与 WiFi SSID 均匹配），跳过写入直接验证")
            st = _wait_wan_up(ctx, c, timeout=float(ctx.cfg["timeouts"]["wan_wait_s"]))
        else:
            _apply_openwrt_config(ctx, c)
            ctx.log.info("配置已写入并 commit，重启使配置生效 ...")
            sshx.reboot(c)
            c.close()
            _board_with_wait(ctx, host, float(ctx.cfg["timeouts"]["reboot_wait_s"]))
            ok = netprobe.wait_tcp(host, 22, timeout=60, source_ip=src, log=ctx.log, what="OpenWrt ssh")
            _expect(ok, "SSH-002", "重启后 22 端口 60s 内未就绪")
            c = sshx.connect(host, user="root", password=ctx.cfg["openwrt_root_password"],
                             source_ip=src, log=ctx.log, retries=3)
            st = _wait_wan_up(ctx, c, timeout=float(ctx.cfg["timeouts"]["wan_wait_s"]))
        ip = (st.get("ipv4-address") or [{}])[0].get("address")
        rc, w, _ = sshx.run(c, "iwinfo 2>/dev/null | grep -E 'ESSID|Channel|Tx-Power'")
        ctx.log.info("WAN 已 up：%s；无线：%s", ip, " / ".join(x.strip() for x in w.strip().splitlines()))
        return {"wan_ip": ip, "wan_up": True, "wifi": w.strip()[:300]}
    finally:
        try:
            c.close()
        except Exception:
            pass


def s8_verified(ctx: Ctx) -> Dict[str, Any]:
    host = ctx.ow_ip
    src = netprobe.source_ip_for(host)
    c = sshx.connect(host, user="root", password=ctx.cfg["openwrt_root_password"],
                     source_ip=src, log=ctx.log, retries=3)
    try:
        rc, out, _ = sshx.run(c, "ping -c 2 -W 3 223.5.5.5 >/dev/null 2>&1; echo PING=$?; "
                                 "nslookup www.baidu.com 127.0.0.1 2>&1 | grep -c 'Address'; "
                                 "iwinfo | grep -E 'ESSID|Channel|Mode' ")
        ping_ok = re.search(r"PING=0", out) is not None
        _expect(ping_ok, "WAN-001", f"路由器 ping 223.5.5.5 失败：{out.strip()[:200]}")
        dns_cnt = re.search(r"\n(\d+)\n", out)
        ssid_ok = out.count("ESSID") >= 2 and ctx.cfg["wifi"]["ssid"] in out
        _expect(ssid_ok, "WIFI-001", f"iwinfo 未看到两个频段的 ESSID {ctx.cfg['wifi']['ssid']!r}：{out.strip()[:200]}")
        rc, w, _ = sshx.run(c, "iwinfo")
        _expect("Channel: 149" in w and "Channel: 11" in w, "WIFI-001",
                "无线信道不是 5G=149 / 2.4G=11，请检查配置")
        return {"ping_223.5.5.5": True, "dns_address_lines": int(dns_cnt.group(1)) if dns_cnt else None,
                "ssid": ctx.cfg["wifi"]["ssid"], "channels": {"5g": 149, "2g": 11}}
    finally:
        c.close()


STEP_FUNCS: Dict[str, Callable[[Ctx], Dict[str, Any]]] = {
    "s0_assets": s0_assets,
    "s1_stock_ready": s1_stock_ready,
    "s2_ssh_unlocked": s2_ssh_unlocked,
    "s3_backup": s3_backup,
    "s4_initramfs_written": s4_initramfs_written,
    "s5_initramfs_booted": s5_initramfs_booted,
    "s6_sysupgrade_done": s6_sysupgrade_done,
    "s7_configured": s7_configured,
    "s8_verified": s8_verified,
}

# 每步的只读说明（用于 dry-run 提示）
STEP_PLAN = {
    "s0_assets": "只读校验 firmware/ 与 stock/ 的哈希、大小、头部魔数",
    "s1_stock_ready": "只读 GET /cgi-bin/luci/api/xqsystem/init_info，确认 model=ra69 且版本=1.0.18",
    "s2_ssh_unlocked": "只读 TCP 22 探测 + SSH 登录确认",
    "s3_backup": "在路由器 /tmp 打包 mtd/nvram/config 并下载到 backup/ssh/",
    "s4_initramfs_written": "对账优先：已是 OpenWrt 则跳过；否则上传 initramfs→ubiformat 非启动分区→切启动槽→reboot",
    "s5_initramfs_booted": "等待 192.168.1.1 出现且 rootfs_type=tmpfs；若已 squashfs 则按对账跳过",
    "s6_sysupgrade_done": "对账优先：已 squashfs 则跳过；否则上传→sysupgrade -T→sysupgrade -n→等待 squashfs",
    "s7_configured": "对账优先：配置已在则跳过；否则写 uci(PPPoE/WiFi/flow offload)→重启→等 WAN up",
    "s8_verified": "只读校验：路由器 ping 223.5.5.5、本地 DNS、iwinfo 双频 SSID 与信道",
}


def execute(ctx: Ctx, step: str, force: bool = False) -> Dict[str, Any]:
    if step not in STEP_FUNCS:
        raise ValueError(f"unknown step {step}")
    st = ctx.state
    if st.status(step) == "done" and not force:
        ctx.log.info("[跳过] %s 已完成（%s）；如需重跑加 --force 或 reset-step", step, STEP_TITLE[step])
        return {"skipped": True, "step": step}
    unmet = st.unmet_deps(step)
    if unmet:
        raise KitError("FLASH-001", f"步骤 {step} 依赖未完成：{unmet}（state/state.json）")
    if ctx.dry_run:
        ctx.log.info("[DRY-RUN] %s %s —— 计划：%s", step, STEP_TITLE[step], STEP_PLAN[step])
        return {"dry_run": True, "step": step, "plan": STEP_PLAN[step]}
    if st.status(step) == "done" and force:
        st.data["steps"][step]["status"] = "pending"
        st.save()
    ctx.log.info("════ 开始 %s %s ════", step, STEP_TITLE[step])
    st.mark_active(step)
    ctx.events.emit("step_start", step=step, attempt=st.data["steps"][step]["attempts"])
    try:
        ev = STEP_FUNCS[step](ctx)
    except KitError as e:
        st.mark_failed(step, e.to_dict())
        ctx.events.emit("step_failed", step=step, error=e.to_dict())
        raise
    except Exception as e:  # noqa
        ke = KitError("INT-001", f"{type(e).__name__}: {e}")
        st.mark_failed(step, ke.to_dict())
        ctx.events.emit("step_failed", step=step, error=ke.to_dict())
        raise ke from e
    st.mark_done(step, ev)
    ctx.events.emit("step_done", step=step, evidence=ev)
    ctx.log.info("════ 完成 %s（%s）════", step, "对账跳过写入" if ev.get("reconciled") else "已执行")
    return ev
