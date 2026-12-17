# 故障排查手册（错误码 + 实战踩坑）

## 0. ax6kit 错误码速查

运行失败时终端与 `logs/run.log` 会打印：

```
[NET-002] 目标在超时内不可达
  detail     : GET http://192.168.1.1:80/ubus 失败: ...
  cause      : ...
  next_action: ...
```

| 错误码 | 含义 | 首要排查 | 下一步 |
|---|---|---|---|
| `CFG-001` | 配置缺失/仍是 `change-me`/非法字符 | `config/kit.config.json`、`secrets.json` 是否从 example 复制并填写 | 填好后 `next --dry-run` |
| `LOCK-001` | 已有另一个 ax6kit 在跑 | `tasklist | findstr python` | 确认无进程后删 `state/.lock` |
| `NET-001` | 没有网卡与目标同网段 | 网线是否接 LAN 口；是否拿到 `192.168.31.x` / `192.168.1.x` | `ipconfig /all`，重插网线 |
| `NET-002` | 目标超时不可达 | 设备重启中 / 网线松 / 网卡禁用 | 等 30 s 重跑 `next`；`netprobe` 看 `reachable` |
| `NET-003` | 默认路由被 USB 共享占走且管理网段无路由 | 正常现象（见 RECOVERY 2.2），除非地址丢失 | 重插网线拿回同网段地址 |
| `NET-004` | 端口通但 HTTP 非 200 / 异常页 | 系统代理、防火墙、访问到了别的设备 | `curl -i http://<ip>/` 看原始响应 |
| `NET-005` | USB 共享网卡与管理网段重叠 | 手机热点网段恰为 `192.168.1.x` / `192.168.31.x` | 断开 USB 共享或换网络 |
| `NET-006` | 非 Windows 运行了自动探测 | 平台不支持 PowerShell 探测 | 换 Windows 或手工执行 COMMANDS |
| `SSH-001` | SSH 认证失败 | 解锁后口令应为 SN 派生，不是 `admin`；确认 `secrets.stock_ssh_password` | 重新核对或重解锁 |
| `SSH-002` | SSH 中断/连接被重置 | 设备重启、Wi-Fi 掉线、网线被碰 | 等 10–30 s 重跑 `next` |
| `SSH-003` | 旧 dropbear 只支持 ssh-rsa | 用了系统 ssh 而非本工具 | 本工具已兼容；手敲时加 `-oHostKeyAlgorithms=+ssh-rsa` |
| `UNLOCK-001` | 22 未开 / 未解锁 | 热点、假对端、DHCP 环节 | 见本文第 1 节 |
| `FLASH-001` | 前置步骤未完成（门禁） | `python -m ax6kit status` | 执行 `next` 从最早未完成步骤走，不要跳步 |
| `FLASH-002` | 文件哈希/大小/魔数不符 | 镜像不完整或放错目录 | 重新下载；`python -m ax6kit verify` |
| `FLASH-003` | 分区判定失败 | `/proc/mtd` 无 `rootfs`+`rootfs_1` 或 `flag_boot_rootfs` 非 0/1 | 手工 `cat /proc/mtd`、`nvram get flag_boot_rootfs` 核对，勿猜 |
| `FLASH-004` | 状态与设备实测矛盾 | state 记录过期/设备被人动过 | `next` 会按实测对账；确需重来用 `run --step sX --force` |
| `FLASH-005` | `sysupgrade -T` 失败 | 镜像与设备不匹配或元数据缺失 | 停止刷写，检查镜像来源 |
| `WAN-001` | PPPoE 未达 up | 账密、WAN MAC、光猫/网线接 WAN 口 | `ifstatus wan`、`logread | grep ppp` |
| `WIFI-001` | 无线未按配置启动 | country/channel 不合法、radio 被禁用 | `iwinfo`、`wifi status`、重启 radio |
| `VER-001` | 型号/版本不符 | 未降级 1.0.18 或误刷别的镜像 | 回 RUNBOOK 第 2 步 |
| `VER-002` | ubus 业务错误 | root 口令不对 / ACL 拒绝 | 核对口令；`reset-step` 后重试 |
| `INT-001` | 未预期异常 | 看 `logs/run.log` traceback | 修环境后重跑 `next` |

---

## 1. 解锁 SSH 阶段（legacy 脚本）

| 现象 | 原因 | 处置 |
|---|---|---|
| `extendwifi_connect` 返回 `{"msg":"dhcp failed!","code":1619}` | AX6 连上热点后没拿到 IP：热点网卡地址不是 `169.254.31.1`，或 `dhcp_peer.py` 未运行 / UDP 67 被拦 | `fix_hotspot_admin.cmd`（管理员）确保 67 入站放行；确认 `dhcp_peer.py` 在跑且打印 `DISCOVER/OFFER/REQUEST/ACK` |
| 返回 `{"msg":"对端路由器不支持此功能","code":1646}` | AX6 拿到的是 **Windows ICS 自带 DHCP** 的 `192.168.137.x`（或拿到租约后探测对端 ICMP 被防火墙拦） | `fix_hotspot_admin.cmd` 里已有两条规则：拦截 `svchost` 出站 UDP 67；放行源 `169.254.31.2` 的全部入站；重启热点后先跑 `fix_hotspot_admin.cmd` 再跑脚本 |
| 返回 `1646` 但日志显示已 ACK `169.254.31.2` | 拿到租约后 AX6 的探测失败，随后 2 秒内拆掉 wl12 | 确认「放行来自 169.254.31.2 的全部入站」规则存在（v3 及以上） |
| 22 端口一直不开 | 假对端没收到 token 请求 / 固件不是 1.0.18 | 看 `fake_peer.py` 窗口有无 `[命中 #1]`；没有则检查 AX6 后台版本、热点 SSID 密码是否与命令一致 |
| 热点开不起来 / 状态不是 On | 无线网卡不支持承载网络，或当前用的是有线网卡开热点 | `netsh wlan show drivers` 看「支持的承载网络: 是」；`hs_test.ps1` 看 state |
| 热点网卡有两个地址 `192.168.137.1` 与 `169.254.31.1` | 正常现象（`fix_hotspot_admin` 特意不删 137.1，否则热点会断） | 无需处理，只要 ICS DHCP 被拦截、由 `dhcp_peer.py` 应答即可 |

## 2. 刷机阶段

| 现象 | 原因 | 处置 |
|---|---|---|
| `s4` 报 `ubiformat` 失败 | 镜像未完整上传 / NAND 坏块 | 重跑 `s4`（会重新校验上传）；仍失败看 `dmesg | tail` |
| 执行 `s4` 后一直访问 `192.168.31.1` | 重启后进的是 initramfs，地址变了 | 用 `192.168.1.1`；`next` 自动切换目标地址 |
| `s6` 后 300 秒没看到 squashfs | sysupgrade 仍在擦写，或启动失败回退 | 先 `netprobe --target 192.168.1.1`；能 ping 通就再 `next`；完全无响应等待 1–2 分钟再看，不要断电 |
| `sysupgrade -T` 返回非 0 | 镜像与设备不匹配 | 停止，核对 sha256 与目标 profile |
| `s7` 后 WAN 不 up | 光猫网线插在 LAN 口 / PPPoE 账密错 / WAN MAC 未克隆 | 网线插 WAN 口；`ifstatus wan` 看 error；核对 `secrets.pppoe_*` 和 `config.wan.macaddr` |
| 拨号成功但电脑访问网页慢/打不开 | DNS 未生效或代理残留 | 路由器 `nslookup www.baidu.com 127.0.0.1`；本机关闭系统代理或 `ipconfig /flushdns` |
| Wi-Fi 搜不到 / 连不上 | radio 被禁、country 不合法、频宽不匹配 | `iwinfo` 看 ESSID；`wifi reload`；确认 country=CN、HE80/HE20 |
| 米家设备离线 | 网段从 `192.168.31.x` 变成 `192.168.1.x` | 重新配网或补 DHCP 静态租约（LuCI → 网络 → DHCP/DNS → 静态地址分配） |
| IPv6 没有 | `wan.ipv6` 未设 auto 或运营商未下发前缀 | `ifstatus wan_6`；确认删掉了冗余 `wan6` 且 `wan.ipv6=auto` |

## 3. 断网/会话中断（本次事故复盘）

| 现象 | 真实原因 | 正确反应 |
|---|---|---|
| 发出 `sysupgrade -n` 后终端/会话端 `502`、`curl` 返回 `000` | 设备正在重启，SSH/HTTP 必然断开，这是预期行为 | 不要重复下发 `sysupgrade`；等 `s6` 轮询或重跑 `next` |
| 电脑整体断网（不是路由器），出现「网络不可达」 | 本机默认路由走了已断开的 Wi-Fi 或网线 | 插网线 / 用手机 USB 共享恢复外网，然后 `netprobe` 确认管理口仍是 `192.168.1.x` |
| 用手机 USB 共享后，能上网但 `192.168.1.1` 不通 | 共享网卡与路由器同网段，或没有同网段地址（网线松） | `netprobe` 看 `errors`（`NET-005` / `NET-001`），断开共享重插网线 |
| 恢复后不知道从哪继续 | 旧脚本无状态 | `python -m ax6kit status` → `python -m ax6kit next` |

## 4. 手工排查命令（只读）

```powershell
# 本机
python -m ax6kit netprobe --target 192.168.1.1 --json
ipconfig /all
route print -4
netstat -ano | findstr ":80 :67 :22"

# 原厂阶段（192.168.31.1）
curl.exe -s http://192.168.31.1/cgi-bin/luci/api/xqsystem/init_info

# OpenWrt 阶段（192.168.1.1）
curl.exe -s -H "Content-Type: application/json" -d '{"jsonrpc":"2.0","id":1,"method":"call","params":["00000000000000000000000000000000","session","login",{"username":"root","password":""}]}' http://192.168.1.1/ubus
```

路由器内排查命令见 `docs/COMMANDS.md`。
