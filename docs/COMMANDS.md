# 命令清单（本机 / 路由器内）

> 全部命令在仓库根目录（例如 `C:\ax6-openwrt`）执行；PowerShell 优先。
> 路由器内命令通过 `ssh root@192.168.1.1` 或本工具 `sshx` 执行；只读优先。

---

## A. 本机：ax6kit CLI

| 目的 | 命令 | 性质 | 说明 |
|---|---|---|---|
| 看断点状态 | `python -m ax6kit status` | 只读 | 表格：步骤/状态/次数/证据/最后错误 |
| 看断点状态（机读） | `python -m ax6kit status --json` | 只读 | 输出 `{current_step, steps:[...]}` |
| 校验本地物料 | `python -m ax6kit verify` | 只读 | 3 个镜像 SHA256/MD5/大小/魔数 |
| 网络体检 | `python -m ax6kit netprobe --target 192.168.1.1` | 只读 | 管理口 / USB 共享 / 可达性 / 冲突 |
| 网络体检（机读） | `python -m ax6kit netprobe --target 192.168.31.1 --json` | 只读 | AI 解析用 |
| 预演下一步 | `python -m ax6kit next --dry-run` | 只读 | 只打印计划，不改 state、不碰设备 |
| 执行下一步 | `python -m ax6kit next` | 写 | 断点续跑入口（自动对账） |
| 执行指定步骤 | `python -m ax6kit run --step s6_sysupgrade_done` | 写 | 有前置门禁；未满足报 `FLASH-001` |
| 预览指定步骤 | `python -m ax6kit run --step s4_initramfs_written --dry-run` | 只读 | 同上 |
| 强制重跑（仍先对账） | `python -m ax6kit run --step s4_initramfs_written --force` | 写 | 已 done 也会重入；内部对账避免重复写 flash |
| 重置某步 | `python -m ax6kit reset-step --step s5_initramfs_booted --reason "manual" --yes` | 写 | 仅人工确认设备状态后用；加 `--with-downstream` 连同下游重置 |
| 单元测试 | `python -m unittest discover -s tests -v` | 只读 | 状态机、锁、依赖 |
| 看事件日志 | `type logs\events.jsonl` 或 PowerShell `Get-Content logs\events.jsonl -Tail 20` | 只读 | 每行一条 JSON 事件 |
| 看运行日志 | `Get-Content logs\run.log -Tail 50` | 只读 | 人读格式 |

### 退出码

| 码 | 含义 |
|---|---|
| 0 | 成功（`netprobe`：可达；`verify`：全部通过） |
| 1 | 步骤/校验失败，错误块已打印，详情见 `logs/run.log` 与 `state/state.json` |
| 2 | `netprobe`：目标不可达 |

---

## B. 本机：解锁阶段（legacy）

```powershell
# 管理员：热点虚拟网卡 169.254.31.1/24 + 防火墙（可重复执行）
legacy\windows\fix_hotspot_admin.cmd

# 管理员：开固定 SSID 的移动热点 / 查状态
powershell -NoProfile -ExecutionPolicy Bypass -File legacy\windows\hs_start.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File legacy\windows\hs_test.ps1

# 假对端（80/TCP）与极简 DHCP（67/UDP），各自一个窗口
python legacy\fake_peer.py
python legacy\dhcp_peer.py

# 触发解锁（本机有线连 AX6）
python legacy\run_unlock.py --ssid <SHARE_SSID> --password <SHARE_PWD> --pwd <ADMIN_PWD>
```

---

## C. 本机：手工等价命令（脱离工具时用）

```powershell
# 原厂状态
curl.exe -s http://192.168.31.1/cgi-bin/luci/api/xqsystem/init_info

# 降级（两步）
curl.exe -X POST "http://192.168.31.1/uploadfile/cgi-bin/luci/;stok=<STOK>/api/xqsystem/upload_rom" -F "image=@stock/miwifi_ra69_firmware_45a77_1.0.18.bin"
curl.exe "http://192.168.31.1/cgi-bin/luci/;stok=<STOK>/api/xqsystem/flash_rom?custom=1"

# 解锁阶段关键请求
# GET /cgi-bin/luci/;stok=<STOK>/api/misystem/extendwifi_connect?ssid=<SHARE_SSID>&password=<SHARE_PWD>
# GET /cgi-bin/luci/;stok=<STOK>/api/xqsystem/oneclick_get_remote_token?username=root&password=admin&nonce=xxx

# SSH 到原厂（旧 dropbear 只支持 ssh-rsa）
ssh -oHostKeyAlgorithms=+ssh-rsa root@192.168.31.1

# SSH 到 OpenWrt
ssh root@192.168.1.1

# 上传镜像并校验（等价于 sshx.put）
scp -O firmware\...-initramfs-factory.ubi root@192.168.31.1:/tmp/ow-init.ubi
ssh -oHostKeyAlgorithms=+ssh-rsa root@192.168.31.1 "sha256sum /tmp/ow-init.ubi"
```

---

## D. 路由器内：原厂 1.0.18（s3/s4 用）

```sh
# 备份
mkdir -p /tmp/ax6bak
cat /proc/mtd > /tmp/ax6bak/mtd.txt
nvram show > /tmp/ax6bak/nvram.txt 2>/dev/null
tar czf /tmp/ax6bak/cfg.tgz /etc/config /data 2>/dev/null

# 分区与启动槽（s4 判定依据）
cat /proc/mtd
nvram get flag_boot_rootfs        # 0=当前 rootfs, 1=当前 rootfs_1
nvram get flag_last_success

# 写 initramfs（目标 = 非当前启动分区；以脚本解析结果为准，勿照抄）
ubiformat /dev/mtd12 -y -f /tmp/ow-init.ubi      # 示例：flag_boot_rootfs=1 时写 mtd12
nvram set flag_boot_rootfs=0
nvram set flag_last_success=0
nvram commit
sync; reboot
```

---

## E. 路由器内：OpenWrt（s5–s8 用）

```sh
# 身份与状态
cat /etc/openwrt_release
ubus call system board          # rootfs_type: tmpfs(initramfs) / squashfs(正式)
cat /proc/mtd

# initramfs 阶段：设置 root 口令（无 SSH 口令时）
# ubus session login(username=root, password="") -> sid
# ubus call luci setPassword '{"username":"root","password":"<NEW>"}'

# sysupgrade（s6）
sha256sum /tmp/sysupgrade.bin
sysupgrade -T /tmp/sysupgrade.bin      # 必须 0
sysupgrade -n /tmp/sysupgrade.bin      # 不保留配置；随后设备重启

# 配置（s7；与 steps.py::_apply_openwrt_config 一致）
uci set network.wan.proto='pppoe'
uci set network.wan.username='<PPP_USER>'
uci set network.wan.password='<PPP_PWD>'
uci set network.wan.mtu='1480'
uci set network.wan.ipv6='auto'
uci delete network.wan6 2>/dev/null
uci set network.wan_mac=device
uci set network.wan_mac.name='wan'
uci set network.wan_mac.macaddr='<WAN_MAC>'
uci set wireless.radio0.country='CN'; uci set wireless.radio0.channel='149'; uci set wireless.radio0.htmode='HE80'; uci set wireless.radio0.disabled='0'
uci set wireless.default_radio0.ssid='<WIFI_SSID>'; uci set wireless.default_radio0.encryption='psk2'; uci set wireless.default_radio0.key='<WIFI_KEY>'
uci set wireless.radio1.country='CN'; uci set wireless.radio1.channel='11'; uci set wireless.radio1.htmode='HE20'; uci set wireless.radio1.disabled='0'
uci set wireless.default_radio1.ssid='<WIFI_SSID>'; uci set wireless.default_radio1.encryption='psk2'; uci set wireless.default_radio1.key='<WIFI_KEY>'
uci set firewall.@defaults[0].flow_offloading='1'
uci set firewall.@defaults[0].flow_offloading_hw='0'
uci commit
reboot

# 验证（s8）
ifstatus wan | grep -E '"up"|address'
ifstatus wan_6 | grep '"up"'
ping -c 2 -W 3 223.5.5.5
nslookup www.baidu.com 127.0.0.1
iwinfo
cat /tmp/dhcp.leases
```

---

## F. 断点状态文件速查

`state/state.json` 结构：

```json
{
  "schema": 1,
  "created_at": "2026-12-17T21:00:00",
  "updated_at": "2026-12-17T21:20:00",
  "steps": {
    "s6_sysupgrade_done": {
      "status": "done",
      "attempts": 2,
      "started_at": "2026-12-17T21:10:00",
      "finished_at": "2026-12-17T21:12:30",
      "evidence": {"rootfs_type": "squashfs", "version": "24.10.8", "revision": "r29233-443ec4032a"},
      "last_error": null
    }
  }
}
```

`status` 取值：`pending` → `active` → `done` / `failed`；`failed` 后再次 `next` 会从该步重试（`attempts` 自增）。
`logs/events.jsonl` 记录 `step_start` / `step_done` / `step_failed`，用于回放。
