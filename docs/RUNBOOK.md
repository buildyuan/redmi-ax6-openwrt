# RUNBOOK —— 红米 AX6（RA69）刷入 OpenWrt 24.10.8 复现步骤

> 适用：红米 AX6（`model=xiaomi.router.ra69`，`hardware=RA69`，IPQ8071A，128 MB NAND / 512 MB RAM）。
> 目标：OpenWrt 24.10.8，`qualcommax/ipq807x`，profile `redmi_ax6`，**stock 布局**（不换 U-Boot、不扩容）。
> 占位符：`<PPP_USER>` `<PPP_PWD>` `<ADMIN_PWD>` `<SSH_PWD>` `<WIFI_SSID>` `<WIFI_KEY>` `<WAN_MAC>` `<SHARE_SSID>` `<SHARE_PWD>`。

---

## 0. 准备

| 项 | 要求 | 检查 |
|---|---|---|
| 系统 | Windows 10/11 | `winver` |
| 网卡 | 1 块有线（接路由器 LAN 口）+ 1 块支持承载网络的无线（开移动热点） | `netsh wlan show drivers` 含「支持的承载网络: 是」 |
| Python | 3.9+ | `python --version` |
| 依赖 | `pip install paramiko` | `python -c "import paramiko"` |
| 镜像 | 见 `firmware/README.md`、`stock/README.md` | `python -m ax6kit verify` 全 OK |
| 配置 | 复制 `config/*.example.json` → `*.json` 并填写 | `python -m ax6kit next --dry-run` 不报 `CFG-001` |
| 备份 | 提前记录：PPPoE 账密、WAN MAC、后台口令、LAN 网段、WiFi SSID/口令 | 建议存本机密码管理器 |

> 本机与路由器连接：网线插 **LAN 口**（不是 WAN 口），本机 IPv4 自动获取，应拿到 `192.168.31.x`（原厂）/ `192.168.1.x`（OpenWrt）。

---

## 1. 确认原厂状态

```powershell
python -m ax6kit netprobe --target 192.168.31.1
curl.exe http://192.168.31.1/cgi-bin/luci/api/xqsystem/init_info
```

期望：`model=xiaomi.router.ra69`、`hardware=RA69`；版本可能是 1.1.17（最新稳定版）。

- 若版本不是 `1.0.18` → 先做第 2 步降级；
- 若已是 `1.0.18` → 直接跳到第 3 步。

---

## 2. 降级到 1.0.18（解锁 SSH 的前提）

上传原厂 1.0.18 并触发刷写（两步都要，只上传不会刷）：

```powershell
# 登录取 stok（口令散列算法：SHA1(nonce + SHA1(pwd + KEY))，KEY 见 legacy/run_unlock.py）
# 可用任意 HTTP 客户端；POST /cgi-bin/luci/api/xqsystem/login 得到 token 即 stok。
curl.exe -X POST "http://192.168.31.1/uploadfile/cgi-bin/luci/;stok=<STOK>/api/xqsystem/upload_rom" -F "image=@stock/miwifi_ra69_firmware_45a77_1.0.18.bin"
# 期望 {"code":0,"downgrade":true}

curl.exe "http://192.168.31.1/cgi-bin/luci/;stok=<STOK>/api/xqsystem/flash_rom?custom=1"
# 期望 {"code":0}；约 10 秒后后台断开，重启后版本为 1.0.18，原配置保留
```

重启后用 `init_info` 复核版本为 `1.0.18`，PPPoE 自动恢复拨号。然后：

```powershell
python -m ax6kit next          # s0 -> s1（s1 会断言版本必须为 1.0.18）
```

---

## 3. 解锁 SSH（假对端 + 热点，legacy 脚本）

原理：让 AX6 以无线中继身份连上热点 → AX6 向网关 `169.254.31.1` 请求 `/cgi-bin/luci/api/xqsystem/token` → 把 token 拼进 shell 执行（开 ssh_en、启动 dropbear）。

```powershell
# 3.1 管理员：把移动热点虚拟网卡固定为 169.254.31.1/24，并配置防火墙（可重复执行）
legacy\windows\fix_hotspot_admin.cmd     # 右键“以管理员身份运行”，结尾应看到 OK

# 3.2 管理员：开启固定 SSID 的移动热点
powershell -NoProfile -ExecutionPolicy Bypass -File legacy\windows\hs_start.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File legacy\windows\hs_test.ps1   # state 应为 On

# 3.3 两个窗口常驻：
python legacy\fake_peer.py               # 监听 0.0.0.0:80
python legacy\dhcp_peer.py               # 监听 0.0.0.0:67（只服务 AX6，响应 169.254.31.2）

# 3.4 触发解锁（本机有线仍连 AX6）
python legacy\run_unlock.py --ssid <SHARE_SSID> --password <SHARE_PWD> --pwd <ADMIN_PWD>
```

成功标志：

- `fake_peer.py` 打印 `[命中 #1] GET /cgi-bin/luci/api/xqsystem/token ...`；
- `run_unlock.py` 打印 22 端口开启；
- 随后：

```powershell
python -m ax6kit next          # s2：真实 SSH 登录验证（口令为 SN 派生，由 secrets.stock_ssh_password 提供）
```

收尾：关闭热点（设置 → 移动热点 → 关），停止 `fake_peer.py` 与 `dhcp_peer.py`。

> 解锁失败（`1646` / `1619` / `1655` / 22 未开）→ 见 `docs/TROUBLESHOOTING.md` 第 1 节。

---

## 4. 自动/半自动刷写（ax6kit 接管）

```powershell
python -m ax6kit status
python -m ax6kit next --dry-run      # 先看这步会做什么
python -m ax6kit next                # 逐次推进：s3 -> s4 -> s5 -> s6 -> s7 -> s8
```

各步骤会发生什么、看什么证据：

| 步骤 | 动作 | 成功证据（写入 state/state.json） |
|---|---|---|
| `s3_backup` | 路由器 `/tmp/ax6bak` 打包 `mtd/nvram/config` 并下载到 `backup/ssh/` | 三个文件大小 > 0 |
| `s4_initramfs_written` | 读 `flag_boot_rootfs` 与 `/proc/mtd` → 选**非当前启动分区** → 上传 initramfs → `ubiformat` → `nvram set flag_boot_rootfs/flag_last_success` → `reboot` | `mtd`、`partition`、`prev_flag/new_flag`、`initramfs_sha256` |
| `s5_initramfs_booted` | 轮询 `192.168.1.1` 的 ubus；`rootfs_type=tmpfs`；必要时用 ubus 设 root 口令；SSH 验证 | `rootfs_type=tmpfs`、`version=24.10.8` |
| `s6_sysupgrade_done` | 上传 sysupgrade（sha256 校验）→ `sysupgrade -T` → `sysupgrade -n` → 等掉线再以 squashfs 上线 | `rootfs_type=squashfs`、`version=24.10.8`、`revision` |
| `s7_configured` | 若未配置：写 uci（PPPoE、WAN MAC、双频 WiFi、flow offload 可选）→ 重启 → 等 `ifstatus wan.up` | `wan_ip`、`wifi` |
| `s8_verified` | 路由器 `ping 223.5.5.5`、`nslookup`、`iwinfo` 双频 ESSID 与信道 | `ping=true`、`channels={5g:149,2g:11}` |

**中途断网/关机了？** 不要重置步骤，直接：

```powershell
python -m ax6kit netprobe --target 192.168.1.1
python -m ax6kit status
python -m ax6kit next
```

详见 `docs/RECOVERY.md`。

---

## 5. 刷后验收

```powershell
# 本机
ping -n 3 192.168.1.1
curl.exe -s -o NUL -w "%{http_code}\n" http://192.168.1.1/          # 200
curl.exe -s -o NUL -w "%{http_code}\n" https://www.baidu.com       # 200

# 路由器内（ssh root@192.168.1.1，口令 = config.openwrt_root_password）
ifstatus wan | grep -E '"up"|address'
ifstatus wan_6 | grep '"up"'
ping -c 2 223.5.5.5
nslookup www.baidu.com 127.0.0.1
iwinfo                                          # 两个 phy：ESSID 与信道
cat /tmp/dhcp.leases                            # 终端陆续上线
```

Wi-Fi 验收：手机/笔记本连接 `<WIFI_SSID>`（WPA2，口令 `<WIFI_KEY>`）能拿 `192.168.1.x` 并上网。

---

## 6. 注意事项（按实战踩坑）

1. **网段变化**：原厂 `192.168.31.0/24` → OpenWrt 默认 `192.168.1.0/24`；米家设备多数可自动重连，固定 IP 的设备需重新配网或补静态租约。
2. **WAN 口 MAC**：必须克隆原厂 WAN MAC（`<WAN_MAC>`），否则部分运营商 BRAS 拒拨（691/678）。
3. **MTU**：PPPoE `mtu=1480`（与原厂一致）。
4. **IPv6**：`wan.ipv6=auto`，`wan_6` 由 pppoe 自动生成；不要再建静态 `wan6` 接口（`@wan` dhcpv6），否则冗余且易误判。
5. **2.4G 锁 20MHz + ch11，5G ch149 + 80MHz**：ch149 块不支持 160MHz；若追求近场 2401Mbps 可改 `HT160`，但同信道干扰更重。
6. **不要**在已有 OpenWrt 运行时手工执行 `ubiformat`；不要 `mtd erase` 任何分区；不要刷 `mediatek/filogic` 或任何非 `redmi_ax6` 镜像。
7. `sysupgrade -n` 不保留配置：所有配置由 `s7` 依据 `config/kit.config.json` 重建。

---

## 7. 回滚到原厂

1. 断电；按住 Reset 插电；灯闪后松手（进入修复模式）。
2. 运行 `tools/MIWIFIRepairTool.x86`（见 `stock/README.md`），网卡选有线，固件选 `stock/miwifi_ra69_firmware_45a77_1.0.18.bin`。
3. 蓝灯闪烁 = 成功；重新设置后台口令并按备份重配 PPPoE / WiFi。
4. 原厂配置备份（若有）只能在原厂固件下恢复。

> 本流程全程不碰 mtd1（MIBIB）与 mtd7（APPSBL），因此官方修复工具始终可用。
