# 断网、手机 USB 共享网络与断点续跑 SOP

> 本文对应一次真实事故：`sysupgrade -n` 发出后会话立刻断开（日志 `502 ... network unreachable`），
> 本机改用**手机 USB 共享网络**恢复外网后，重新连回 `192.168.1.1` 完成配置与验证。
> 目标：**中断不丢进度、恢复后不重复刷写、请求不被 USB 共享网卡带偏**。

---

## 1. 中断可能发生在哪、设备会是什么状态

| 中断时刻 | 设备实际状态 | 恢复后用哪个地址 | 下一步怎么做 |
|---|---|---|---|
| `s4` 上传 initramfs 时（网线松动/拔掉） | 原厂 1.0.18，`192.168.31.1` | `192.168.31.1` | 重跑 `python -m ax6kit next`（s4 会重新上传并校验） |
| `s4` 刚发出 `reboot` 时 | 启动中（几秒～几十秒无响应） | 先 `192.168.31.1` 消失，后 `192.168.1.1` 出现 | 直接 `python -m ax6kit next`，`s5` 会轮询等待，不会重复写 flash |
| `s5` initramfs 阶段断电 | 内存版系统消失，重新上电仍从已写入的分区启动 initramfs | `192.168.1.1` | `next` 会重新探测 ubus，若已是 tmpfs 直接继续 |
| `s6` 已启动 `sysupgrade -n`，随后断网 | 设备正在擦写/重启，最后进入 squashfs | `192.168.1.1` | `next`：`s5` 发现 squashfs → 记为已完成；`s6` 对账通过不再上传 |
| `s7` 写完配置 `reboot` 期间断网 | 已 squashfs，配置在 overlay 中 | `192.168.1.1` | `next` 进 `s7`：配置比对一致 → 不再写入，只等 WAN up / 直接验证 |
| `s8` 验证期间断网 | 已配置完成 | `192.168.1.1` | `next` 重跑 `s8`（只读校验） |

> 任何情况下都不要 `python -m ax6kit reset-step <已完成的步骤>`，也不要在已连上 `192.168.1.1`（OpenWrt）时手工执行 `ubiformat`。
> 若怀疑状态文件与实际不符：`python -m ax6kit run --step sX --force`，步骤内部会**先对账**再决定是否写入。

---

## 2. 恢复步骤（含 USB 共享网络）

### 2.1 先修好“本机到路由器”的链路

1. 确认网线插在 AX6 的 **LAN 口**（不是 WAN 口），本机有线网卡状态 Up。
2. 地址自动获取（DHCP）；查看：

```powershell
python -m ax6kit netprobe --target 192.168.1.1
```

期望输出类似（`management` = 管理口，`usb_tether` = 手机 USB 共享）：

```
target=192.168.1.1:80 reachable=True source_ip=192.168.1.5
adapters:
  - [down      ] WLAN        192.168.1.127/24   Intel(R) Wi-Fi 6 AX201 ...
  - [usb_tether] 以太网 2     192.168.42.129/24  Remote NDIS Compatible Device gw=192.168.42.1
  - [management] 以太网       192.168.1.5/24     Realtek USB GbE ...            gw=192.168.1.1
```

关键点：

- **断开的网卡会保留旧 IP**（如 `WLAN` 显示 `192.168.1.127` 但状态 Disconnected）。工具按 `Status=Up` 过滤，不会误把 Wi-Fi 当管理口；你手工排查时也要注意。
- `usb_tether` 有默认网关是正常的（外网走手机）；到 `192.168.1.1` 走的是 `management` 网卡的 on-link 路由，两者不冲突。
- 若 USB 共享网卡地址落入 `192.168.1.0/24` 或 `192.168.31.0/24`，工具报 `NET-005`（同网段冲突）：断开手机 USB 共享，改连普通 Wi-Fi 或用另一台设备提供外网，不要让共享网卡和路由器同网段。

### 2.2 手机 USB 共享网络的正确用法（只当外网，不当管理口）

- 需要外网时（例如查文档、下载镜像）：插 USB，手机开启「USB 网络共享」，本机会新增一块 `Remote NDIS` 类网卡并获得默认路由。
- 刷机操作**只走有线管理口**：`ax6kit` 所有 HTTP/SSH 请求都通过 `netprobe.source_ip_for(目标)` 取管理口 IP 并 `source_address` 绑定，不会从 USB 共享口发出。
- 刷机阶段**不需要外网**：`sysupgrade -n` 后 AX6 会短暂断网，本机即便有 USB 共享也帮不上路由器；耐心等 `s6` 轮询完成即可。
- 若 USB 共享网卡被识别成管理口（极少见：手机品牌描述里出现「以太网」且地址恰为 192.168.1.x）→ 断开 USB 共享后重跑 `netprobe` 确认。

### 2.3 恢复断点续跑

```powershell
python -m ax6kit netprobe --target 192.168.1.1   # 或 192.168.31.1（未进 OpenWrt 前）
python -m ax6kit status                            # 看哪一步是 active/failed/pending
python -m ax6kit next                              # 从最早未完成步骤继续（内部自动对账）
```

`next` 可能出现的「恢复型」输出：

| 输出 | 含义 |
|---|---|
| `对账：192.168.1.1 已是 OpenWrt（rootfs_type=tmpfs），跳过 initramfs 写入` | 说明 s4 实际已完成，s4 记为 done，继续 s5 |
| `对账：当前已是 squashfs（24.10.8），说明 s6 实际已完成` | s5/s6 记为 done，继续 s7 |
| `配置已存在（PPPoE 账号与 WiFi SSID 均匹配），跳过写入直接验证` | s7 不会再次重启 |
| `当前步骤 sX 上次失败，本次为第 N 次尝试` | 之前失败过；`state.json` 的 `last_error` 里有错误码与 detail |
| `[NET-002] 目标在超时内不可达 ...` | 设备还没起来或网线没接好：等 30 秒重跑 `next`，不要 reset |

### 2.4 恢复后的稳定性检查（再结束会话）

```powershell
python -m ax6kit status                      # 期望 s8 也 done（或当前停在 s8）
```

- 若某步显示 `failed`：看 `logs/run.log` 末尾的错误块（含 `[错误码] 标题 / detail / cause / next_action`），
  先按 `next_action` 处置，再 `python -m ax6kit next` 重试；
- 如果失败原因是网络（`NET-002` / `SSH-002`）：**先 `netprobe` 确认管理口在线**，再 `next`；同一错误连续 3 次先别硬重试，看设备指示灯；
- `s6` 成功后建议手动复核一次（只读）：

```powershell
ssh root@192.168.1.1 "cat /etc/openwrt_release; iwinfo | grep -E 'ESSID|Channel'"
```

---

## 3. 明确禁止的操作（恢复期尤其重要）

| 禁止 | 原因 |
|---|---|
| 对已是 OpenWrt 的设备再执行 `ubiformat /dev/mtdN` | 会覆盖正常系统，重启回 initramfs，配置全丢 |
| 在 initramfs 阶段执行 `sysupgrade` 以外的写入（`mtd write`、`nvram set flag_boot_rootfs` 反向改） | 可能启动到空分区 |
| 删除 `state/state.json` 后从 s0 重来 | 会丢失对账依据（虽然对账仍会保护，但 events 审计链断掉） |
| 同时运行两个 `ax6kit` | 已被 `state/.lock` 拦截（`LOCK-001`） |
| 刷写过程中拔网线/断电 | 最坏情况下设备无法启动，只能走 `MIWIFIRepairTool` 救砖 |
| 强行 `reset-step --with-downstream` 后直接刷 | 下游状态被重置，可能重复执行；仅在人工确认设备状态后使用 |
