# -*- coding: utf-8 -*-
"""统一错误码与异常类型。

每个错误码都带「原因」和「下一步动作」，CLI 与日志直接输出，AI/人均可据此排障。
"""

from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class ErrSpec:
    code: str
    title: str
    cause: str
    next_action: str


REGISTRY = {
    "CFG-001": ErrSpec(
        "CFG-001", "配置缺失或仍为占位符",
        "config/kit.config.json 或 config/secrets.json 不存在，或仍含 change-me 占位符。",
        "先复制 *.example.json 并填写真实值（secrets 不入库）。"),
    "LOCK-001": ErrSpec(
        "LOCK-001", "已有另一个 ax6kit 进程在运行",
        "state/.lock 存在（上次异常退出可能遗留锁文件）。",
        "tasklist 确认无 python 在跑后，删除 state/.lock 再重试。"),
    "INT-001": ErrSpec(
        "INT-001", "未预期的内部异常",
        "步骤代码抛出了未分类异常（通常为环境差异或依赖缺失）。",
        "保留 logs/run.log 末尾 traceback，修复后从 status 显示的步骤续跑。"),
    "NET-001": ErrSpec(
        "NET-001", "找不到到目标网段的管理网卡",
        "本机没有任何网卡持有目标 IP 同网段的 IPv4 地址（网线松、网卡被禁用、DHCP 未拿到）。",
        "确认网线接的是路由器 LAN 口；`ipconfig` 应看到 192.168.31.x 或 192.168.1.x。"),
    "NET-002": ErrSpec(
        "NET-002", "目标在超时内不可达",
        "TCP 探测/HTTP 请求超时。常见于：路由器重启中、网卡还在协商、断网后未恢复。",
        "运行 `python -m ax6kit netprobe` 看管理口与路由；若设备正在重启，等灯稳后重试同一命令。"),
    "NET-003": ErrSpec(
        "NET-003", "管理网段走错网卡（默认路由被 USB 共享网络占用）",
        "USB 共享网络（手机/热点）插入后抢了默认路由，且管理网卡没有到目标网段的 on-link 路由。",
        "保持管理网卡拿到同网段地址即可；若地址丢失，重插网线或重新 DHCP。请求已按源地址绑定。"),
    "NET-004": ErrSpec(
        "NET-004", "目标端口已开放但 HTTP 响应异常",
        "端口通但返回非 200 或非预期页面（可能是别的服务、固件界面不同、代理拦截）。",
        "curl -i 看原始响应；关闭系统代理或把目标加入例外。"),
    "NET-005": ErrSpec(
        "NET-005", "同网段地址冲突（USB 共享网络与管理口网段重叠）",
        "USB 共享网卡的地址落在 192.168.1.0/24 或 192.168.31.0/24，路由出现歧义。",
        "断开手机 USB 共享或换一个不同网段的共享方式；不要把手机热点设成 192.168.1.x。"),
    "NET-006": ErrSpec(
        "NET-006", "当前系统不支持自动探测",
        "netprobe 的自动步骤仅实现 Windows 10/11（PowerShell）。",
        "换 Windows 运行自动步骤，或按 docs/COMMANDS.md 手工执行等价命令。"),
    "SSH-001": ErrSpec(
        "SSH-001", "SSH 认证失败",
        "口令错误、尚未解锁（原厂 22 关闭）、或解锁后密码未按预期生成。",
        "原厂 22 应先用 legacy/run_unlock.py 解锁；SSH 密码来自 SN 派生（见 docs/RUNBOOK.md）。"),
    "SSH-002": ErrSpec(
        "SSH-002", "SSH 连接中断/被重置",
        "刷写重启、Wi-Fi 掉线、网线被碰、KEX 失败等。",
        "等待 10-30 秒后重试同一步；`python -m ax6kit status` 会按实际设备状态对账。"),
    "SSH-003": ErrSpec(
        "SSH-003", "旧版 dropbear 主机密钥算法不兼容",
        "原厂固件只支持 ssh-rsa 主机密钥，现代客户端默认不协商。",
        "使用本工具自带 sshx（已自动放开 ssh-rsa），或命令行加 -oHostKeyAlgorithms=+ssh-rsa。"),
    "UNLOCK-001": ErrSpec(
        "UNLOCK-001", "SSH 尚未解锁",
        "22 端口未开放或无登录能力。热点/假对端/DHCP 环节不满足（1646/1619/1655 等）。",
        "按 docs/TROUBLESHOOTING.md 的「解锁」一节检查热点 169.254.31.1、80 放行、ICS DHCP 拦截，然后重跑解锁。"),
    "FLASH-001": ErrSpec(
        "FLASH-001", "前置步骤未完成（断点门禁拒绝执行）",
        "尝试执行某一步，但其依赖步骤在 state/state.json 中不是 done。",
        "运行 `python -m ax6kit next` 从最早的未完成步骤继续，不要跳步。"),
    "FLASH-002": ErrSpec(
        "FLASH-002", "文件哈希不符或缺失",
        "镜像被截断/损坏/放错目录，或与官方 sha256sums 不一致。",
        "重新下载并按 firmware/README.md 校验；不要用哈希不符的镜像刷机。"),
    "FLASH-003": ErrSpec(
        "FLASH-003", "分区判定失败",
        "/proc/mtd 找不到 rootfs/rootfs_1，或分区大小异常，或 flag_boot_rootfs 非 0/1。",
        "只读执行 `cat /proc/mtd`、`nvram get flag_boot_rootfs` 人工核对；禁止猜测分区直接写。"),
    "FLASH-004": ErrSpec(
        "FLASH-004", "设备状态与断点记录矛盾",
        "state 记录与实际探测到的设备状态不一致（例如 state 说未刷但设备已是 squashfs）。",
        "用 `--force` 重新对账（reconcile）：本工具只认设备实测状态，不重复写入。"),
    "FLASH-005": ErrSpec(
        "FLASH-005", "sysupgrade 镜像元数据校验失败",
        "`sysupgrade -T` 返回非 0：镜像与设备不匹配或元数据不完整。",
        "停止刷写；核对镜像目标为 qualcommax/ipq807x redmi_ax6 且哈希正确。"),
    "WAN-001": ErrSpec(
        "WAN-001", "PPPoE 拨号未成功",
        "WAN 接口未 up 或无 IPv4 地址。常见于账号密码错、WAN MAC 未克隆（需与原厂 WAN MAC 一致）、光猫/网线接错口。",
        "`ifstatus wan` 看 error；确认网线接 WAN 口、wan.macaddr 为原厂 WAN MAC、账密正确。"),
    "WIFI-001": ErrSpec(
        "WIFI-001", "无线未按配置启动",
        "无线 radio 被禁用、国家码/信道不允许或 hostapd 未起。",
        "`iwinfo` 看 ESSID/信道；确认 country=CN、ch149(5G,HE80) 与 ch11(2G,HE20) 可用。"),
    "VER-001": ErrSpec(
        "VER-001", "设备型号或固件版本不符合预期",
        "init_info 显示的型号/版本与 1.0.18 不符（可能未降级或被升级）。",
        "先完成/复核降级到 1.0.18（RUNBOOK 第 2 节），再继续。"),
    "VER-002": ErrSpec(
        "VER-002", "ubus/OpenWrt 接口返回业务错误",
        "登录失败或接口调用被 ACL 拒绝。",
        "检查口令；必要时 `--reset-step` 后重试，或手工 LuCI 核对。"),
}


class KitError(Exception):
    def __init__(self, code: str, detail: str = "", *, cause: Optional[str] = None,
                 next_action: Optional[str] = None):
        self.code = code
        self.detail = detail
        spec = REGISTRY.get(code) or ErrSpec(code, "未知错误", "", "")
        self.spec = spec
        self.cause = cause or spec.cause
        self.next_action = next_action or spec.next_action
        super().__init__(self.render())

    def to_dict(self):
        return {
            "code": self.code,
            "title": self.spec.title,
            "detail": self.detail,
            "cause": self.cause,
            "next_action": self.next_action,
        }

    def render(self) -> str:
        lines = [f"[{self.code}] {self.spec.title}"]
        if self.detail:
            lines.append(f"  detail     : {self.detail}")
        lines.append(f"  cause      : {self.cause}")
        lines.append(f"  next_action: {self.next_action}")
        return "\n".join(lines)
