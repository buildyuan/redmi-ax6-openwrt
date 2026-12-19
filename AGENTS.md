# AGENTS.md —— 红米 AX6 刷 OpenWrt 的 AI 执行手册

> 你在协助一次**真实的刷机操作**。设备是用户唯一的家庭主路由，写错分区或重复刷写会直接导致断网甚至变砖。
> 本文件是**快速入口**：约束你的行为（**只读优先、先对账后动作、一次一步、失败不硬闯**），并按「准备 → 刷机 → 验收/回滚」给出全过程。
> **仓库定位**：红米 AX6（RA69 / IPQ8071A）刷入 **OpenWrt 24.10.8**（`qualcommax/ipq807x` / `redmi_ax6`，**stock 布局**）的可断点续跑工具包。
> **不改路线**：不换 U-Boot、不扩容分区、不动 `mtd1`（MIBIB）/ `mtd7`（APPSBL）、不刷非 `redmi_ax6` 镜像。
> **默认角色**：你是操作员（执行命令并读取结果），不是发明新刷法的人。

---

## 1. 任务与边界

- 目标设备：红米 AX6（`redmi,ax6` / `xiaoqiang RA69`，IPQ8071A，128 MB NAND）。
- 目标系统：OpenWrt 24.10.8（`qualcommax/ipq807x` → `redmi_ax6`），**stock 布局**（不改 U-Boot、不扩容分区）。
- 流程固定，不得改变顺序或替换路线：
  `降级 1.0.18` → `解锁 SSH（legacy）` → `s0..s3` → `s4 写 initramfs（非当前分区）` → `s5 进 initramfs` → `s6 sysupgrade -n` → `s7 重配` → `s8 验证`。
- 你的默认角色：**执行 admin/operator 命令并读结果**，不是发明新刷法。

---

## 2. 绝对禁止（铁律，任何理由都不可绕过）

1. **设备是用户唯一家庭主路由**。刷机期间不要断电、拔网线、关热点；遇到不确定状态先停下并询问，而不是重试破坏性命令；一次只推进一步。
2. 设备已是 OpenWrt（`192.168.1.1` 在线，`rootfs_type` 为 `tmpfs` 或 `squashfs`）时，**禁止**执行 `ubiformat`、`mtd write`、`nvram set flag_boot_rootfs`（除 `s4` 内部在确认仍为原厂 1.0.18 后执行）。已对账就视为完成，不重复写。
3. **只通过 `python -m ax6kit next` 推进**（每调用一次只跑一个步骤）；**禁止**跳过 `state` 依赖直接执行更后面的步骤；**禁止**手工改/删 `state/state.json`（只通过 `run/reset-step/next` 变更）。
4. **`sysupgrade -n` 后断网是正常的**：SSH/HTTP 断开（`502`/`curl 000`）表示设备在重启，不是失败；等 `s6` 轮询或重跑 `next` 即可，**禁止**重复下发 `sysupgrade`。
5. **禁止**执行任何擦除分区表/引导分区的命令（`mtd erase /dev/mtd1`、`/dev/mtd7`、`mtd erase` 任何分区、`dd` 到 mtd 设备等）。
6. **禁止**在没有用户明确要求时删除或修改：`state/state.json`、`logs/events.jsonl`、`backup/`、`config/kit.config.json`、`config/secrets.json`。
7. **敏感信息只进本地文件**：`secrets.json` 或任何真实口令、PPPoE 账号、SN、MAC、后台口令、热点口令只写入 `config/secrets.json` 与 `config/kit.config.json`（均被 `.gitignore` 忽略），**禁止**在回复、命令示例、日志演示、git 提交或截图中回显。
8. **不把刷机和其他改造混在一起**：IPTV 隔离、多拨、插件、主题等一律等刷机及 `s8` 验收通过后再做。
9. 非 Windows 环境不要执行 `netprobe` 与步骤脚本（会报 `NET-006`）；不要试图用 Linux 命令绕过（设备探测语义不同）。
10. 不要通过修改配置里的 `stock_version` 等值来“骗过”检查（如 `VER-001`）。

---

## 3. 仓库地图：什么时候读哪个文件

| 文件 | 给 AI 的用途 |
|---|---|
| `README.md` | 项目背景、工具边界、状态机与旧脚本的区别 |
| `AGENTS.md`（本文件） | **总入口**：铁律、仓库地图、准备/执行/恢复/验收全过程、工具说明、门禁、错误码决策树、汇报格式 |
| `docs/RUNBOOK.md` | 从开箱降级、解锁 SSH 到刷后验收的完整复现步骤 |
| `docs/RECOVERY.md` | 断网 / 手机 USB 共享网络 / 断点续跑 SOP |
| `docs/TROUBLESHOOTING.md` | 错误码、解锁阶段 `1619/1646/1655`、刷机阶段排错 |
| `docs/COMMANDS.md` | 本机与路由器内的手工命令清单（脱离工具时对照） |
| `docs/CHANGE_PLAN.md` | 历史事故与脚本改造记录（理解为何这样设计；不要删除） |
| `firmware/README.md` | OpenWrt 24.10.8 三个镜像的下载地址、大小、SHA256 |
| `stock/README.md` | 原厂 1.0.18 固件下载、MD5、救砖用途 |
| `config/*.example.json` | 配置模板；复制为 `*.json` 后填写，绝不提交真实值 |
| `legacy/README.md` | 解锁 SSH 的热点 / 假对端 / DHCP 脚本说明与顺序 |
| `legacy/windows/` | 需**右键以管理员身份运行**的热点与防火墙准备脚本（`.cmd` / `.ps1`） |
| `ax6kit/` | 核心工具源码（状态机、步骤、探测、SSH）；需要确认行为时直接读代码 |
| `tests/test_state.py` | 状态机单元测试，可先跑一遍确认环境 |
| `state/`、`logs/`、`backup/` | 运行期产物（gitignore）；不要手工编辑或公开 |

---

## 4. 工具说明（ax6kit）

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

## 5. 标准操作循环（严格按序）

```
1) python -m ax6kit status --json            → 读 current_step 与 last_error
2) python -m ax6kit netprobe --target <当前管理地址> --json
      管理地址：原厂阶段 192.168.31.1；OpenWrt 阶段 192.168.1.1
      reachable=false → 先修链路（见 §9），不要执行 next
3) python -m ax6kit next --dry-run           → 确认计划符合预期
4) python -m ax6kit next                     → 执行一步（一次只推进一步）
5) 重复 1~4，直到 s8 为 done 或出现 failed
```

**要求**：一轮对话只推进**一步**并汇报；不要在一条命令里串多个步骤（`next` 每调用一次只跑一个步骤）。
如果一步执行时间较长（s4 写 flash、s6 sysupgrade 等待），耐心等待并在超时后读 `status` 判断，而不是重启进程、另起进程或 `Ctrl+C` 后重来。

---

## 6. 状态机与门禁

| 步骤 | 名称 | 前置 | 动作摘要 | 通过的关键证据 | 何时自动对账跳过 | 典型失败码 |
|---|---|---|---|---|---|---|
| `s0_assets` | 物料校验 | — | 校验 3 个本地文件哈希/大小/魔数，检查配置占位符 | `verify` 全部 OK；无 `CFG-001` | — | `CFG-001` `FLASH-002` |
| `s1_stock_ready` | 原厂就绪 | s0 | 只读访问 `192.168.31.1` 的 `init_info`，断言 `model=xiaomi.router.ra69`、版本 `1.0.18` | `romversion=1.0.18` | — | `NET-002` `VER-001` |
| `s2_ssh_unlocked` | SSH 已解锁 | s1 | 探测 22 端口并用 `stock_ssh_password` 真实登录 | SSH 登录成功 | — | `UNLOCK-001` `SSH-001/003` |
| `s3_backup` | 备份 | s2 | 在路由器打包 `mtd.txt` / `nvram.txt` / `cfg.tgz` 并下载到 `backup/ssh/` | 三个文件均 > 0 字节 | 文件已存在且非空 | `SSH-002` |
| `s4_initramfs_written` | 写 initramfs | s3 | 未在 OpenWrt → 解析 `/proc/mtd` + `flag_boot_rootfs` → 上传 initramfs → `ubiformat` **非当前启动分区** → 写 flag → reboot；若已是 OpenWrt 则跳过 | `mtd`、`partition`、`initramfs_sha256` | `192.168.1.1` 已是 OpenWrt → 直接完成，**绝不写 flash** | `FLASH-003` `NET-002` |
| `s5_initramfs_booted` | 进入 initramfs | s4 | 轮询 `192.168.1.1`，确认 `rootfs_type=tmpfs`、版本 `24.10.8`；必要时设 root 口令并 SSH 验证 | `rootfs_type=tmpfs` | 已是 `squashfs` → 记为已完成 | `NET-002` `SSH-002` |
| `s6_sysupgrade_done` | 正式系统 | s5 | 上传 sysupgrade（sha256 校验）→ `sysupgrade -T` → `sysupgrade -n` → 等掉线再上线为 `squashfs` 且版本 `24.10.8` | `rootfs_type=squashfs`、`version=24.10.8` | 已是 `squashfs` 且版本正确 → 直接完成，**绝不重复刷** | `FLASH-005` `NET-002` `VER-001` |
| `s7_configured` | 写配置 | s6 | 比对 `uci get`：写入 PPPoE / WAN MAC / 双频 WiFi / flow offload → 重启 → 等 `ifstatus wan` up；一致则只等 WAN up | `wan_up=true`、`wan_ip` 非空 | 配置已是目标值 → 不写不重启 | `WAN-001` `SSH-002` |
| `s8_verified` | 验收 | s7 | 路由器 ping `223.5.5.5`、本地 DNS、`iwinfo` 双频 ESSID 与信道（5G ch149 / 2.4G ch11） | `ping=true`、两个 ESSID 出现 | — | `WAN-001` `WIFI-001` |

`state.status`：`pending → active → done | failed`。`failed` 后重跑 `next` 即从该步重试（`attempts+1`）。
任何 “跳过、写不对、状态矛盾”的疑点，先看 `state/state.json` 的 `evidence` 与 `last_error.code`。

> 地址切换点：**`s4` 重启前**管理地址为 `192.168.31.1`；**`s4` 重启后**变为 `192.168.1.1`（`s5..s8` 都用它）。
> 断点状态在 `state/state.json`；日志在 `logs/run.log`（人读）与 `logs/events.jsonl`（机读）。

---

## 7. 准备阶段（刷机前一次性完成）

### 7.1 环境检查（Windows 10/11）

- 主机：**一块有线网卡**接 AX6 的 **LAN 口**（不是 WAN 口）；**一块支持承载网络的无线网卡**用于开移动热点（解锁 SSH 用）。
- 软件：Python 3.9+；`pip install paramiko`；全程刷机**不需要外网**（只有提前下载镜像需要）。
- 检查命令：

```powershell
python --version
python -c "import paramiko; print(paramiko.__version__)"
netsh wlan show drivers | findstr "支持的承载网络"
```

> `支持的承载网络: 是` 才可走 legacy 热点解锁。若你的环境不是 Windows，`netprobe`/自动步骤不可用（`NET-006`），应停下并说明原因，不靠猜命令硬刷。

### 7.2 放置文件（仓库不含二进制，必须自备）

OpenWrt 24.10.8（`qualcommax/ipq807x`，profile `redmi_ax6`）放入 `firmware/`，**不要改名**：

| 文件 | 大小（字节） | SHA256 |
|---|---|---|
| `openwrt-24.10.8-qualcommax-ipq807x-redmi_ax6-initramfs-factory.ubi` | 14024704 | `8884693025b2e7d88742bf1337738455be9770c9045ac49a401489fe3d0708e0` |
| `openwrt-24.10.8-qualcommax-ipq807x-redmi_ax6-squashfs-sysupgrade.bin` | 12738854 | `e2572550abe652dca786a29fdb516e973185c18abfbaf5f09bc298114d36b807` |
| `openwrt-24.10.8-qualcommax-ipq807x-redmi_ax6-squashfs-factory.ubi`（备用） | 13500416 | `6a41fd36750689a1183b8a26f0942c91c0edf18f45f356dde855ce2b44f0396c` |

原厂 1.0.18 放入 `stock/`（解锁前置降级 + 救砖用）：

| 文件 | 大小（字节） | MD5 |
|---|---|---|
| `miwifi_ra69_firmware_45a77_1.0.18.bin` | 29361084 | `148b1ba175a445166990ec1755445a77` |

- 下载源见 `firmware/README.md`、`stock/README.md`；**绝对不要**用 `mediatek/filogic`（AX6000 / RB06）或其他机型的镜像。
- AI 不应擅自联网下载；除非用户明确要求，并按 README 的哈希复核。

### 7.3 向用户收集信息（只填本地，不回显）

**开始前必须向用户确认**：机型标签是 AX6 / RA69；当前原厂版本；是否有原厂 WAN MAC 与 PPPoE 账密；可接受刷机期间短暂断网；是否有 Windows 管理员权限与支持承载网络的无线网卡。信息缺失就问，不要编造。

| 变量 | 写入 | 说明 |
|---|---|---|
| PPPoE 账号、密码 | `secrets.json`：`pppoe_user`、`pppoe_password` | 运营商宽带账号，刷后由 `s7` 配置 |
| 原厂 WAN MAC | `kit.config.json`：`wan.macaddr` | **必须克隆原厂 WAN MAC**，否则部分 BRAS 会拒拨（691/678） |
| 原厂后台口令 | `secrets.json`：`stock_admin_password` | 登录 `192.168.31.1` 用 |
| 解锁后 SSH 口令 | `secrets.json`：`stock_ssh_password` | 为 SN 派生口令，不是后台口令 |
| 热点 SSID / 密码 | `secrets.json`：`share_ssid`、`share_password` | 解锁阶段临时热点，可自定 |
| 目标 WiFi SSID / 密码 | `kit.config.json`：`wifi.ssid`、`wifi.key` | 刷后双频共用，WPA2 (`psk2`) |
| OpenWrt root 口令 | `kit.config.json`：`openwrt_root_password` | 刷后 SSH / LuCI 管理口令 |
| 原厂侧信息 | 用户自行留存 | PPPoE 之外，建议记录原厂 LAN 网段、WiFi 设置、是否有 IPTV/多拨等特殊配置 |

> 任何真实值都**不要**出现在聊天回复、命令示例、git 提交中。示例文件里只有占位符 `change-me` / `aa:bb:...`。

### 7.4 生成配置文件

```powershell
# 在仓库根目录（例如 C:\redmi-ax6-openwrt-kit）
copy config\kit.config.example.json config\kit.config.json
copy config\secrets.example.json    config\secrets.json
notepad config\kit.config.json
notepad config\secrets.json
```

必填默认：`stock_ip=192.168.31.1`、`openwrt_ip=192.168.1.1`、`stock_version=1.0.18`、`openwrt_version=24.10.8`；
`wan.proto=pppoe`、`wan.mtu=1480`、`wan.macaddr=<原厂 WAN MAC>`；
`wifi.country=CN`、`radio0: 5g/ch149/HE80`、`radio1: 2g/ch11/HE20`（如无特殊要求不要改）。

### 7.5 只读预检（不碰设备）

```powershell
python -m ax6kit verify
python -m ax6kit status --json
python -m ax6kit next --dry-run
python -m ax6kit netprobe --target 192.168.31.1 --json
python -m unittest discover -s tests -v
```

期望：`verify` 三个物料 OK；`next --dry-run` 不报 `CFG-001`；`netprobe` 显示 `reachable=True` 且有 `management` 网卡地址为 `192.168.31.x`。不满足就先修环境/物料，**不要继续**。

---

## 8. 执行全过程（AI 按阶段操作）

```
准备（下镜像/填配置/校验）
   └─► 确认原厂状态（若版本不是 1.0.18 → 降级到 1.0.18）
          └─► 解锁 SSH（legacy：Windows 热点 + fake_peer + dhcp_peer + run_unlock）
                 └─► ax6kit 接管：s0 → s1 → s2 → s3 → s4 → s5 → s6 → s7 → s8
```

### 阶段 1 · 确认原厂状态并降级到 1.0.18（人工/半自动）

1. 本机有线接 AX6 的 LAN 口，确认 `http://192.168.31.1` 可访问；记录 `init_info`：
   `model=xiaomi.router.ra69`、`hardware=RA69`、当前版本（可能是 `1.1.x`）。
2. 若版本已是 `1.0.18`：直接进入阶段 2（或先跑 `python -m ax6kit next` 让 `s0`/`s1` 通过）。
3. 若版本不是 `1.0.18`：按 `docs/RUNBOOK.md` 第 2 节执行降级到 `1.0.18`（两步：`upload_rom` 上传原厂 `1.0.18` → `flash_rom?custom=1` 触发刷写；需要先登录拿 `stok`）。
4. 等待重启后用 `init_info` 复核 `1.0.18`，原配置和 PPPoE 应保留。
5. 然后执行 `python -m ax6kit next`，让 `s0_assets`、`s1_stock_ready` 通过并停在 `s2` 之前。

> 注意：版本不是 `1.0.18` 时 `s1` 会报 `VER-001`；不要绕过或修改配置里的 `stock_version` 来“骗过”检查。

### 阶段 2 · 解锁 SSH（legacy，Windows，管理员）

前置：原厂 `1.0.18`、无线网卡支持承载网络、本机有线仍连 AX6。

```powershell
# 2.1 管理员：配置热点虚拟网卡 169.254.31.1/24 与防火墙（可重复执行，需右键以管理员身份运行）
legacy\windows\fix_hotspot_admin.cmd

# 2.2 管理员：开启固定 SSID 的热点并检查（应为 On）
powershell -NoProfile -ExecutionPolicy Bypass -File legacy\windows\hs_start.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File legacy\windows\hs_test.ps1

# 2.3 两个常驻窗口，分别运行：
python legacy\fake_peer.py     # 80/TCP 假对端
python legacy\dhcp_peer.py     # 67/UDP 极简 DHCP，只服务 AX6，发 169.254.31.2

# 2.4 触发解锁（用 secrets 中的热点信息与后台口令）
python legacy\run_unlock.py --ssid <SHARE_SSID> --password <SHARE_PWD> --pwd <STOCK_ADMIN_PWD>
```

成功标志：`fake_peer.py` 出现 `[命中 #1] GET /cgi-bin/luci/api/xqsystem/token`；`run_unlock.py` 提示 22 端口开启；随后 `python -m ax6kit next` 通过 `s2_ssh_unlocked`。

收尾：关闭 Windows 移动热点；停止 `fake_peer.py` 与 `dhcp_peer.py` 两个窗口。

失败：`1619 / 1646 / 1655`、22 未开、热点不是 On → 按 `docs/TROUBLESHOOTING.md` 第 1 节逐项查（UDP 67 放行、ICS DHCP 拦截、源 `169.254.31.2` 入站放行、热点 SSID/密码一致），**不要连点重试**。

### 阶段 3 · ax6kit 接管（s2 → s8，按循环推进）

**每轮对话只推进一个步骤**，严格按 §5 的循环：

```powershell
python -m ax6kit status --json
python -m ax6kit netprobe --target <当前地址>        # s4 前用 192.168.31.1；s4 重启后用 192.168.1.1
python -m ax6kit next --dry-run                      # 先看这一步做什么
python -m ax6kit next                                # 执行唯一一步
```

- 若 `netprobe` 不可达：先修链路（见 §9），不要执行 `next`。
- 每次 `next` 后读输出与 `state/state.json` 的 `evidence`，用 §11 格式简报。
- 单步执行时间长（`s4` 写 flash 重启、`s6` 等待 sysupgrade）：耐心等待，不要另起进程，不要 `Ctrl+C` 后重来。
- 需要只跑某一步时用 `python -m ax6kit run --step <步骤名> --dry-run`；仅在门禁阻挡且确认前置完成时才用 `--force`（内部仍会先对账）。
- **禁止**：手动 `ubiformat`、手动 `sysupgrade`、手改 `state/state.json`、删除 `state/`、对已完成步骤 `reset-step`（除非用户明确要求且已核对设备实际状态）。

各步要点（详细命令/证据见 `docs/RUNBOOK.md` 第 4 节与 `docs/COMMANDS.md`）：

- **s3 备份**：产物在 `backup/ssh/`，三个文件非空即通过；提醒用户另存一份。
- **s4 写 initramfs**：会读取 `/proc/mtd` 与 `flag_boot_rootfs`，自动选择**非当前启动分区**写入，然后切启动槽并重启；重启后地址变为 `192.168.1.1`。若对账发现已是 OpenWrt 会直接记完成，**绝不写 flash**。
- **s5 进入 initramfs**：若已经 `squashfs` 会跳过；`tmpfs` 即成功；必要时自动设置 root 口令并验证 SSH。
- **s6 正式系统**：上传 → `sha256` 校验 → `sysupgrade -T` → `sysupgrade -n` → 等待 `squashfs`。**下发后会话断开是预期**；`next` 会等设备上线，不要重复下发。
- **s7 配置与重启**：写入 PPPoE、WAN MAC、WiFi、flow offload；若配置已一致只等 WAN up。WAN 不 up → 检查光猫→AX6 **WAN 口**网线、PPPoE 账密、WAN MAC（详见排错手册）。
- **s8 验收**：只读验证公网 ping、本地 DNS、双频 SSID 与信道（5G 149 / 2.4G 11）。

---

## 9. 失败处置与中断恢复

### 9.1 失败处置决策树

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

### 9.2 中断 / 断网 / USB 共享网络（恢复协议）

现场断网时先读 `docs/RECOVERY.md`，核心动作只有三步：

```powershell
python -m ax6kit netprobe --target 192.168.1.1   # 还在原厂阶段则用 192.168.31.1
python -m ax6kit status
python -m ax6kit next
```

| 中断点 | 设备实际状态 | 用哪个地址恢复 | 怎么继续 |
|---|---|---|---|
| `s4` 上传中/重启中断 | 原厂 1.0.18 或刚写入 initramfs | 先 `192.168.31.1`，后 `192.168.1.1` | `next` 自动对账，不重复写 flash |
| `s6` sysupgrade 后断网 | 正在擦写/重启，最终 `squashfs` | `192.168.1.1` | `next` 等上线；不要重复 `sysupgrade` |
| `s7` 重启期间断网 | 已是 OpenWrt，配置已写入 | `192.168.1.1` | `next` 比对配置，一致则只等 WAN |
| 本机外网断了 | 路由器正常 | 管理口仍走有线 | 手机 USB 共享只当外网；不要把共享网卡配成 `192.168.1.x` / `192.168.31.x`（`NET-005`） |

- 网线必须插在 AX6 的 **LAN 口**；断开的无线网卡保留旧 IP 是正常现象，`netprobe` 按 `Status=Up` 判断。
- 禁止：删除 `state/state.json` 从头刷、强行 `reset-step --with-downstream`、同时运行两个 `ax6kit`（`LOCK-001`）、恢复期间拔网线/断电。
- 同一错误连续 2 次失败就停下，按 §11 汇报证据，不要死循环重试。

---

## 10. 验收、交付与回滚

### 10.1 刷后验收（`s8` 之外再人工复核）

```powershell
ping -n 3 192.168.1.1
curl.exe -s -o NUL -w "%{http_code}\n" http://192.168.1.1/       # 期望 200
# 路由器内（ssh root@192.168.1.1）：
ifstatus wan | grep -E '"up"|address'
ifstatus wan_6 | grep '"up"'
ping -c 2 223.5.5.5
nslookup www.baidu.com 127.0.0.1
iwinfo
cat /tmp/dhcp.leases
```

- 手机/笔记本连接新 SSID，应拿到 `192.168.1.x` 并可上网；双频 ESSID 均出现、信道 149 / 11。
- **知会用户的变化**：LAN 网段由 `192.168.31.0/24` 变为 `192.168.1.0/24`，原固定 IP 设备/米家设备可能需要重新配网或补静态租约；管理地址改为 `http://192.168.1.1`。
- 若 `s7` 配置了 PPPoE，默认开启 IPv6 `wan.ipv6=auto`（由 pppoe 自动生成 `wan_6`，不要再建静态 `wan6`）。

### 10.2 交付清单（给用户）

- 已完成的 `s0..s8` 状态与关键证据；
- 新管理地址、WiFi SSID/频段、root 口令的存放位置（不写明文）；
- 备份位置：`backup/ssh/`（`mtd.txt`、`nvram.txt`、`cfg.tgz`）与 `state/state.json`、`logs/`；
- 回滚方法（见 10.3）；
- 尚未验证/需用户实机确认的项（手机连接、原固定 IP 设备、特殊宽带业务等）。

### 10.3 回滚到原厂（救砖同法）

1. 断电，按住 Reset 插电，灯闪后松手进入修复模式；
2. 在 Windows 运行 `tools/MIWIFIRepairTool.x86`，选择有线网卡与 `stock/miwifi_ra69_firmware_45a77_1.0.18.bin` 刷回；
3. 蓝灯闪烁即成功；重设后台口令并按用户备份重配 PPPoE / WiFi；
4. 原厂配置备份只能在原厂固件下恢复。

> 本流程全程不碰 `mtd1` / `mtd7`，所以官方修复工具始终可用；不要执行 `mtd erase` 任何分区。

---

## 11. 输出与汇报格式（给用户/父代理）

每次执行后汇报（简洁，不贴整屏 JSON）：

```
【步骤】sX <标题/阶段>
【结果】done / failed / skipped（对账）/ dry-run
【证据】关键字段（如 rootfs_type=squashfs、version=24.10.8、wan_ip=…、mtd/partition/initramfs_sha256）
【备份】backup/ssh/…（涉及 s3/s6 时）
【若失败】错误码 + detail 摘要 + next_action + 我已做的只读检查（netprobe 摘要）
【下一步】具体命令（通常是 `python -m ax6kit next`）
```

需要结构化数据时用 `--json` 并只摘关键字段；日志路径：`logs/run.log`（人读）、`logs/events.jsonl`（机读）。

**最终汇报**：改了什么/刷了什么、验收结果（WAN、WiFi、信道、ping/DNS）、备份位置、回滚命令、未解决事项。

---

## 12. 敏感信息与外部行为

- 用户提供的口令/宽带账号**只能**写入 `config/secrets.json`（本地、已 gitignore），不进入命令历史演示、日志输出、回复正文；或直接用占位符提示用户自行填写。
- 不主动访问外网下载镜像（除非用户明确要求）；下载必须校验 `firmware/README.md` 中的哈希。
- 不执行 `git push`、不发消息给第三方、不上传日志。
- 修改本仓库文件前先说明理由；不删除 `docs/CHANGE_PLAN.md` 记录的历史踩坑。

---

## 13. 常见错误码速查（详细见 `docs/TROUBLESHOOTING.md`）

| 错误码 | 含义 | 立即动作 |
|---|---|---|
| `CFG-001` | 配置缺失或仍是 `change-me` | 填好 `kit.config.json` 与 `secrets.json` 后 `next --dry-run` |
| `NET-001/002` | 无同网段网卡 / 目标不可达 | 检查网线是否接 LAN 口、是否在重启；等 30 秒 `netprobe` |
| `NET-003` | 网络探测异常 | `netprobe` 查看 adapters 明细与 IP 配置 |
| `NET-005` | USB 共享网段与管理网段重叠 | 断开 USB 共享或换网络（不要用 `192.168.1.x`/`192.168.31.x`） |
| `NET-006` | 非 Windows 环境运行 `netprobe`/步骤脚本 | 停下说明原因，不靠 Linux 命令绕过 |
| `SSH-001` | SSH 口令不对 | 核对 `stock_ssh_password`；不要把后台口令当 SSH 口令 |
| `SSH-002` | SSH 被重置（常见于重启） | 等 10–30 秒重跑 `next`，不要 `reset-step` |
| `SSH-003` | SSH 登录失败/端口异常 | 确认 `s2` 解锁是否完成；查 `docs/TROUBLESHOOTING.md` |
| `UNLOCK-001` | 22 未开 / 未解锁 | 按 `TROUBLESHOOTING.md` 第 1 节检查热点、假对端、DHCP |
| `FLASH-001` | 前置未完成（门禁） | `status` 找到最早未完成项，用 `next` 顺序推进 |
| `FLASH-002` | 镜像哈希/大小/魔数不符 | 重新下载或放错目录；禁止用坏镜像继续 |
| `FLASH-003` | 分区无法判定 | 停手，让用户 `cat /proc/mtd`、`nvram get flag_boot_rootfs` 后核对 |
| `FLASH-004` | 状态与实测矛盾 | `run --step <X> --force` 触发对账；仍矛盾则停止请用户确认 |
| `FLASH-005` | `sysupgrade -T` 失败 | 停止刷写，核对镜像来源与目标 profile |
| `WAN-001` | PPPoE 未 up | 查 WAN 口网线、账密、WAN MAC 克隆；看 `ifstatus wan` |
| `WIFI-001` | 双频未按配置启动 | 查 `country=CN`、信道 149/11、radio 是否启用；`wifi reload` |
| `VER-001` | 型号/版本不符 | 回到阶段 1：确认型号与 `1.0.18` 降级 |
| `LOCK-001` | 已有另一个 ax6kit 在运行 | 确认无残留进程后再清理 `state/.lock`，不要并行跑 |
| `INT-001` | 未预期异常 | 读 `logs/run.log` 末尾 traceback，不猜测、不擅自改权限 |

---

## 14. 一句话版本

> 先 `verify` + `netprobe` + `next --dry-run`；原厂不是 `1.0.18` 先降级；Windows 管理员走 legacy 热点解锁 SSH；之后只用 `python -m ax6kit next` 一步一步从 `s0` 推到 `s8`；断开不代表失败，对账不重复写；`s8` 后复核 WAN/DNS/双频；出问题看错误码并按 `RECOVERY.md` / `TROUBLESHOOTING.md` 处置。
