# AGENTS.md —— 给 AI / 自动体的执行说明

> 你在协助一次**真实的刷机操作**。设备是用户唯一的家庭主路由，写错分区或重复刷写会直接导致断网甚至变砖。
> 本文件约束你的行为：**只读优先、先对账后动作、一次一步、失败不硬闯**。

---

## 1. 任务与边界

- 目标设备：红米 AX6（`redmi,ax6` / `xiaoqiang RA69`，IPQ8071A，128 MB NAND）。
- 目标系统：OpenWrt 24.10.8（`qualcommax/ipq807x` → `redmi_ax6`），**stock 布局**（不改 U-Boot、不扩容分区）。
- 流程固定，不得改变顺序或替换路线：
  `降级 1.0.18` → `解锁 SSH（legacy）` → `s0..s3` → `s4 写 initramfs（非当前分区）` → `s5 进 initramfs` → `s6 sysupgrade -n` → `s7 重配` → `s8 验证`。
- 你的默认角色：**执行 admin/operator 命令并读结果**，不是发明新刷法。

---

## 2. 绝对禁止（任何理由都不可绕过）

1. 设备已是 OpenWrt（`192.168.1.1` 在线，`rootfs_type` 为 `tmpfs` 或 `squashfs`）时，**禁止**执行 `ubiformat`、`mtd write`、`nvram set flag_boot_rootfs`（除 `s4` 内部在确认仍为原厂 1.0.18 后执行）。
2. **禁止**跳过 `state` 依赖直接执行更后面的步骤；**禁止**手动改 `state/state.json`（只通过 `run/reset-step/next` 变更）。
3. **禁止**在 `sysupgrade -n` 下发后重复下发 `sysupgrade`——会话断开（`502`/`curl 000`）是设备重启的正常表现，等 `s6` 轮询或重跑 `next` 即可。
4. **禁止**执行任何擦除分区表/引导分区的命令（`mtd erase /dev/mtd1`、`/dev/mtd7`、`dd` 到 mtd 设备等）。
5. **禁止**在没有用户明确要求时删除或修改：`state/state.json`、`logs/events.jsonl`、`backup/`、`config/kit.config.json`、`config/secrets.json`。
6. **禁止**把 `secrets.json` 或任何真实口令、PPPoE 账号、SN、MAC 写入回复、日志演示、git 提交或截图。
7. **禁止**在刷机过程中做断电、拔网线、关闭热点等破坏性动作；遇到不确定状态先停下并询问，而不是重试破坏性命令。
8. 非 Windows 环境不要执行 `netprobe` 与步骤脚本（会报 `NET-006`）；不要试图用 Linux 命令绕过（设备探测语义不同）。

---

## 3. 工具说明（ax6kit）

| 工具 | 作用 | 是否改状态/设备 | 何时用 |
|---|---|---|---|
| `python -m ax6kit status [--json]` | 读断点状态 | 否 | 每次介入的第一条命令 |
| `python -m ax6kit verify [--json]` | 校验本地镜像 | 否 | 刷前、上传前怀疑镜像时 |
| `python -m ax6kit netprobe --target <ip> [--json]` | 网卡角色/可达性体检 | 否 | 断网、换网络、USB 共享后、每次 `next` 失败时 |
| `python -m ax6kit next --dry-run` | 预演下一步 | 否 | 执行前先看计划 |
| `python -m ax6kit next` | 执行最早未完成步骤 | 是 | 正常推进/断点续跑的唯一入口 |
| `python -m ax6kit run --step <sX> [--force] [--dry-run]` | 执行指定步骤 | 视步骤 | 仅当 `next` 被门禁拦住而你需要显式确认某步；`--force` 仍先对账 |
| `python -m ax6kit reset-step --step <sX> --yes [--with-downstream]` | 人为把某步置回 pending | 是（状态） | 仅用户明确要求，且你已核对设备实际状态 |
| `python legacy/run_unlock.py ...` | 解锁 SSH | 是（触发 AX6 连热点） | 仅在 `s2` 报 `UNLOCK-001` 且用户确认热点/假对端在运行时 |
| `legacy/windows/fix_hotspot_admin.cmd` | 管理员配置热点网卡与防火墙 | 是（本机防火墙/IP） | 需要用户**右键以管理员身份运行**，AI 通常无法代跑 |

---

## 4. 标准操作循环（严格按序）

```
1) python -m ax6kit status --json            → 读 current_step 与 last_error
2) python -m ax6kit netprobe --target <当前管理地址> --json
      管理地址：原厂阶段 192.168.31.1；OpenWrt 阶段 192.168.1.1
      reachable=false → 先修链路（见 §6），不要执行 next
3) python -m ax6kit next --dry-run           → 确认计划符合预期
4) python -m ax6kit next                     → 执行一步（一次只推进一步）
5) 重复 1~4，直到 s8 为 done 或出现 failed
```

**要求**：一轮对话只推进**一步**并汇报；不要在一条命令里串多个步骤（`next` 每调用一次只跑一个步骤）。
如果一步执行时间较长（s4 写 flash、s6 sysupgrade 等待），耐心等待并在超时后读 `status` 判断，而不是重启进程。

---

## 5. 状态机与门禁

| 步骤 | 前置 | 动作摘要 | 何时自动对账跳过 | 典型失败码 |
|---|---|---|---|---|
| `s0_assets` | — | 校验镜像哈希/魔数、检查配置占位符 | — | `CFG-001` `FLASH-002` |
| `s1_stock_ready` | s0 | GET `init_info`，断言 model=ra69、版本=1.0.18 | — | `NET-002` `VER-001` |
| `s2_ssh_unlocked` | s1 | TCP 22 + SSH 真登录 | — | `UNLOCK-001` `SSH-001/003` |
| `s3_backup` | s2 | 打包并下载 mtd/nvram/config | 文件已存在且非空 | `SSH-002` |
| `s4_initramfs_written` | s3 | 未在 OpenWrt → 解析 `/proc/mtd` + `flag_boot_rootfs` → 上传 → `ubiformat` 目标分区 → 写 flag → reboot | `192.168.1.1` 已是 OpenWrt → 直接完成，**绝不写 flash** | `FLASH-003` `NET-002` |
| `s5_initramfs_booted` | s4 | 轮询 ubus `system.board`；tmpfs=就绪；必要时设 root 口令；SSH 验证 | 已是 squashfs → 记为已完成 | `NET-002` `SSH-002` |
| `s6_sysupgrade_done` | s5 | 上传（sha256）→ `sysupgrade -T` → `sysupgrade -n` → 等掉线再上线为 squashfs 且版本=24.10.8 | 已是 squashfs 且版本正确 → 直接完成，**绝不重复刷** | `FLASH-005` `NET-002` `VER-001` |
| `s7_configured` | s6 | 比对 `uci get`：一致则只等 WAN up；否则写 uci → reboot → 等 `ifstatus wan` up | 配置已是目标值 → 不写不重启 | `WAN-001` `SSH-002` |
| `s8_verified` | s7 | 路由器 ping 223.5.5.5、nslookup、iwinfo 双频 ESSID/信道 | — | `WAN-001` `WIFI-001` |

`state.status`：`pending → active → done | failed`。`failed` 后重跑 `next` 即从该步重试（`attempts+1`）。
任何 “跳过、写不对、状态矛盾”的疑点，先看 `state/state.json` 的 `evidence` 与 `last_error.code`。

---

## 6. 失败处置决策树

```
命令失败 → 读错误块 [CODE] + detail + next_action
├─ 网络类 NET-001/NET-002/NET-003/NET-005
│    → python -m ax6kit netprobe --target <地址> --json
│    → 看 adapters[].kind：management 是否存在且 Status=Up、地址在目标网段
│    → 若刚换过 USB 共享网络：确认 management 仍为有线口（status=Up 且 ip 在 192.168.1.x / 192.168.31.x）
│    → reachable=false 且设备可能正在重启：等 30 s 再 netprobe；仍不可达 → 询问用户网线/指示灯
├─ SSH-001/UNLOCK-001：解锁未完成或口令不对 → 不要反复重试登录；让用户按 RUNBOOK §3 走 legacy 解锁
├─ SSH-002：连接被重置（常见于 reboot 后）→ 等 10–30 s，`next` 重试；勿 reset-step
├─ FLASH-001：依赖未完成 → `status` 看哪个前置未 done，先完成它，不要 --force 跳步
├─ FLASH-002：镜像哈希/大小不符 → 停止，让用户重新准备镜像；禁止用坏镜像继续
├─ FLASH-003：分区无法判定 → 停止，让用户手工 `cat /proc/mtd` + `nvram get flag_boot_rootfs` 后再决定
├─ FLASH-004：状态与实测矛盾 → `run --step <X> --force` 触发对账；仍矛盾则停止并请用户确认
├─ WAN-001：确认网线接 WAN 口、光猫正常、账密（用户输入）与 WAN MAC；`ifstatus wan` 看 error
└─ 其它/未知 INT-001：读 logs/run.log 末尾 traceback；不猜测、不自行升级权限或改系统
```

**同一错误连续失败 2 次**：停止自动重试，向用户报告错误码、已执行命令、`netprobe` 摘要与建议动作，等待指示。

---

## 7. 输出与汇报格式（给用户/父代理）

每次执行后汇报（简洁）：

```
【步骤】sX <标题>
【结果】done / failed / skipped（对账）/ dry-run
【证据】关键字段（如 rootfs_type=squashfs, version=24.10.8, wan_ip=…）——不要把完整 json 贴满屏
【若失败】错误码 + detail 摘要 + next_action + 我已做的只读检查（netprobe 摘要）
【下一步】具体命令（通常是 `python -m ax6kit next`）
```

需要结构化数据时用 `--json` 并只摘关键字段；日志路径：`logs/run.log`（人读）、`logs/events.jsonl`（机读）。

---

## 8. 敏感信息与外部行为

- 用户提供的口令/宽带账号**只能**写入 `config/secrets.json`（本地、已 gitignore），不进入命令历史演示、日志输出、回复正文；或直接用占位符提示用户自行填写。
- 不主动访问外网下载镜像（除非用户明确要求）；下载必须校验 `firmware/README.md` 中的哈希。
- 不执行 `git push`、不发消息给第三方、不上传日志。
- 修改本仓库文件前先说明理由；不删除 `docs/CHANGE_PLAN.md` 记录的历史踩坑。
