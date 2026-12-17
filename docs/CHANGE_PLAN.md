# 刷机脚本检查结论与更新项（按优先级）

> 检查对象：原工作目录 `C:\ax6-openwrt` 下的 `verify.sh`、`unlock/run_unlock.py`、
> `unlock/ax6ssh.py`、`unlock/ow_ssh.py`、`unlock/fake_peer.py`、`unlock/dhcp_peer.py`、
> `unlock/fix_hotspot_admin.ps1`、`unlock/hs_*.ps1` 及 `RUNBOOK.md`。
>
> 实际场景：`sysupgrade -n` 发出后会话立即断开（`502 network unreachable`），
> 本机改为**手机 USB 共享网络**恢复外网后，重新回到 `192.168.1.1` 继续配置。
> 原则：**不改变原有刷机流程与目标**（stock 布局：降级 1.0.18 → 解锁 → initramfs → sysupgrade -n → 重配），
> 只在外围补状态、门禁、网络、校验与提示。

---

## 总览

| 优先级 | 编号 | 一句话 | 落地位置（本仓库） |
|---|---|---|---|
| P0 | P0-1 | 无断点状态记录，异常退出后不知道走到哪 | `ax6kit/state.py`、`state/state.json` |
| P0 | P0-2 | 存在重复刷入（重复 ubiformat / 重复 sysupgrade）与跳步风险 | `ax6kit/steps.py`（s4/s6 对账 + `FLASH-001` 门禁） |
| P0 | P0-3 | 网络异常被吞成业务返回、无重试与退避 | `ax6kit/httpc.py`、`sshx.py`、`steps.py::_board_with_wait`、`legacy/run_unlock.py` |
| P0 | P0-4 | 多网卡 / USB 共享网络无适配，请求可能走错网卡 | `ax6kit/netprobe.py`、`cli.py::netprobe` |
| P0 | P0-5 | 重启/掉线窗口靠人工等，无法判定“重启完成” | `ax6kit/netprobe.py::wait_tcp/wait_closed`、`steps.py` s5/s6 |
| P0 | P0-6 | 关键步骤校验不足（端口≠可登录、哈希、rootfs_type、分区硬编码） | `ax6kit/verify.py`、`sshx.put`、`steps.py` s4/s6/s8 |
| P1 | P1-1 | 日志零散、失败只有 `EXC ...`，无法提示原因 | `ax6kit/errors.py`、`logx.py`、`logs/run.log`、`logs/events.jsonl` |
| P1 | P1-2 | 上传非原子（`cat > 目标`），半截文件会被继续使用 | `sshx.py::put`（`.part` → sha256 → `mv`） |
| P1 | P1-3 | 无并发保护，两个脚本可同时操作路由器 | `state.py::StateLock`（`LOCK-001`） |
| P1 | P1-4 | 口令/地址/路径硬编码，敏感信息散落在脚本与文档 | `config/*.example.json`、`legacy/windows/fix_hotspot_admin.*` |
| P1 | P1-5 | 配置写入与重启不幂等，重跑即重写重启 | `steps.py::s7_configured`（先比对 uci 再决定） |
| P2 | P2-1 | 多份重复脚本（`mac_peer.rb`/`peer.rb`/`upstream/`/`ax6ssh.py`/`ow_ssh.py`） | 归入 `legacy/` 并标 deprecated，README 说明 |
| P2 | P2-2 | 热点脚本健壮性（强依赖 WinRT / 网卡名称） | `legacy/windows/*`（按 IP 特征定位网卡、相对路径） |
| P2 | P2-3 | 文档与实测有出入（mtd13、SSH 口令 `admin`） | `docs/RUNBOOK.md`、`docs/TROUBLESHOOTING.md` |
| P2 | P2-4 | 刷后可选优化（IPv6、flow offload）混在核心流程里 | 配置化（`kit.config.json`），写入 evidence |
| P2 | P2-5 | 无自动化测试 | `tests/test_state.py`，后续加 fake ssh/ubus 测试 |

---

## P0（不修则可能刷坏或无法安全续跑）

### P0-1 断点状态记录缺失

- **位置**：`unlock/run_unlock.py`（无状态）、`unlock/ow_ssh.py`（即席命令）、`RUNBOOK.md`（步骤靠人工勾选）。
- **原因**：中断（重启、断网、关终端、蓝屏）后，没有任何持久记录能说明「哪些步骤真正完成了」。
  本次事故里，`sysupgrade -n` 发出后会话直接 `502`，只能凭记忆判断是否已刷完。
- **影响**：轻则重复劳动与误判；重则对已 squashfs 的设备再次上传/写入。
- **方案**：`state/state.json`（schema 固定，`os.replace` 原子写，断电不产生半截 JSON）：
  每步记录 `status / attempts / started_at / finished_at / evidence / last_error`；
  `evidence` 必须是可复核事实（如 `mtd=12, partition=rootfs, sha256=…, version=24.10.8, rootfs_type=squashfs`）。
  配套 `logs/events.jsonl` 追加每步开始/完成/失败事件。

### P0-2 避免重复刷入 / 跳过依赖步骤

- **位置**：原流程中 `ubiformat /dev/mtd12 -y -f /tmp/ow-init.ubi`、`sysupgrade -n /tmp/sysupgrade.bin` 都是一次性手工命令；`ax6ssh.py` / `ow_ssh.py` 不判断设备状态，给什么命令就执行什么。
- **原因**：如果脚本化后无脑重试，在「设备已经是 OpenWrt」时重跑 `ubiformat` 会把正常系统覆盖成 initramfs；模式判断错误的设备甚至可能写到正在运行的分区。
- **影响**：重复刷入导致配置丢失、长时间断网；写错分区可能无法启动。
- **方案**：
  1. **依赖门禁**：`flash.py::execute()` 先查 `unmet_deps()`，未完成直接 `FLASH-001`；
  2. **设备实测对账（reconcile）优先于状态文件**：
     - `s4` 开始前先探测 `192.168.1.1` 是否已是 OpenWrt（ubus `system.board`）→ 是则直接 `mark_done(reconciled=true)`，不写 flash；
     - `s5` 若发现 `rootfs_type=squashfs` → 视为 `s6` 也已完成；
     - `s6` 开始前先读 `rootfs_type`：`squashfs` 且版本正确 → 直接完成；`tmpfs` 才上传并 `sysupgrade -n`；
     - `s7` 先比对 `uci get network.wan.proto/username` 与无线 SSID：一致则不再写 uci、不再重启；
  3. **分区不硬编码**：`s4` 从 `/proc/mtd` 解析 `rootfs`/`rootfs_1` 的 mtd 编号与大小，必须两者都在、目标大小 ≥ 64 MiB，写完 `nvram get` 回读确认，否则 `FLASH-003` 停止。

### P0-3 断网重试与“网络错误 ≠ 业务失败”

- **位置**：`unlock/run_unlock.py` 的 `get()` 把异常吞成字符串 `"EXC ..."` 并继续下一步；`login()` 只请求一次；`unlock/ax6ssh.py::connect()`、`unlock/ow_ssh.py` 一次失败即抛异常；所有请求都没有 keepalive。
- **原因**：设备重启/热点抖动是常态，旧代码把网络异常和接口返回混在一起，脚本会拿着 `EXC` 继续跑后面的步骤；而连接类异常又没有任何重试。
- **影响**：误把「暂时掉线」当作「接口失败」继续操作；或一次抖动整个流程中断，得人工从头来。
- **方案**：
  - 传输层统一抛 `KitError("NET-002"/"SSH-002")`，业务层错误使用独立错误码（`VER-001/VER-002/FLASH-005` 等），只有网络类错误才进入重试；
  - 重试策略：HTTP 单次超时 8–15 s、SSH 连接 3 次退避（2 s、4 s）、`set_keepalive(15)` 保活；
  - 所有“等设备重启/上线”改为带日志的轮询（`_board_with_wait` 每 3 s 探测、每 10 s 汇报一次），超时才报错并给出下一步建议。

### P0-4 USB 共享网络 / 多网卡适配

- **位置**：全部原脚本均未考虑本机有多块网卡；`ow_ssh.py` 固定 `192.168.1.1`，`run_unlock.py` 固定 `192.168.31.1`，请求不绑定源地址。
- **原因**：本次恢复时插入了手机 USB 共享（RNDIS）网卡并新增默认路由；同时本机还可能有 Wi-Fi（残留地址）、蓝牙 PAN、热点虚拟网卡（`169.254.31.1`）。一旦 USB 共享网卡被误判为管理口、或共享网段与 `192.168.1.0/24` 重叠，请求会走错口或直接不通。
- **影响**：脚本报「目标不可达」但实际上网线正常；或请求从共享网卡发出导致 `192.168.1.1` 访问失败。
- **方案**：`ax6kit/netprobe.py`
  - 网卡角色判定顺序：`status != Up` → `down`（**断开的 WLAN 会保留旧 IP，必须排除**）→ 描述/名称命中 `RNDIS|Remote NDIS|iPhone|Android|USB Ethernet|Tether|手机|网络共享` → `usb_tether` → 在线且与目标同网段 → `management` → 有默认网关 → `uplink`；
  - 每次请求都通过 `netprobe.source_ip_for(target_ip)` 取管理口 IP，并用 `source_address=(ip, 0)` 绑定（HTTP、SSH 均支持）；
  - 同网段冲突检测：USB 共享网卡地址若落在 `192.168.1.0/24` 或 `192.168.31.0/24` → `NET-005`；
  - `python -m ax6kit netprobe` 输出一份体检报告（管理口 / USB 共享 / 各网卡），AI 与人都能直接读。

### P0-5 重启与掉线窗口的判定

- **位置**：原 RUNBOOK/操作靠人工「约 10 秒后 Web 断开」「约 2–3 分钟自动重启」；没有任何脚本化等待与状态判定。
- **原因**：`s4` 之后管理地址从 `192.168.31.1` 变成 `192.168.1.1`；`s6` 之后设备会先离线再以 squashfs 上线。只 `sleep` 固定秒数会在慢启动/快启动时误判。
- **影响**：等待不足导致下一步直接失败；等待过久浪费时间；最坏是在旧系统仍在线时误以为新系统已就绪而继续写入。
- **方案**：
  - `s5` / `s6` 用 `_board_with_wait()` 轮询 ubus `system.board`，以 `rootfs_type` 作为阶段判据（`tmpfs`=initramfs，`squashfs`=正式系统）；
  - `s6` 发出 `sysupgrade -n` 后先 `wait_closed(80, 30s)`（允许已先掉线），再等 `rootfs_type=squashfs`，总超时 `timeouts.sysupgrade_wait_s`（默认 300 s）；
  - 超时错误文案直接提示：设备可能仍在重启，稍后重跑 `python -m ax6kit next` 会按实测对账继续（不会重复刷写）。

### P0-6 关键步骤校验不足

- **位置**：
  - `run_unlock.py`：只轮询 22 端口，**端口开放不等于 SSH 可登录**；
  - `ax6ssh.py::put`：用 `stdin.write(data)` 写远端文件，无任何校验；后一次 initramfs 上传也只比对了 MD5（OK），但流程没有把「远端校验」定为强制；
  - `RUNBOOK.md` 把目标分区写成固定 `mtd12/mtd13`；实测该机型在 OpenWrt 下 `/proc/mtd` 只有 `rootfs`（mtd12），硬编码风险高；
  - `sysupgrade -n` 后没有断言 `rootfs_type=squashfs` 与版本号。
- **影响**：上传截断后刷入 → `FLASH-005` 或变砖；解锁误判后后续全部失败；写错分区。
- **方案**：
  - `verify.py`：对 initramfs / sysupgrade / stock 三件套做 大小 + SHA256（stock 为 MD5）+ 头部魔数/包头校验（`UBI#`、`sysupgrade-redmi_ax6`、`HDR1`）；
  - `sshx.put()`：上传到 `<path>.part` → 远端 `sha256sum` 对比本地 → `mv`，不符自动重传（默认 2 次）；
  - `s2`：SSH 真实登录并执行命令成功才 `mark_done`；
  - `s4`：按 `/proc/mtd` 解析 + 大小校验 + `nvram get` 回读；
  - `s6`：`sysupgrade -T` 必须返回 0（否则 `FLASH-005` 停止）；上线后断言 `rootfs_type=squashfs` 且版本 = 24.10.8；
  - `s8`：路由器侧 `ping 223.5.5.5`、`nslookup`、`iwinfo` 双频 ESSID/信道断言。

---

## P1（影响可维护性与现场排障效率）

### P1-1 日志与失败原因提示

- **位置**：全部脚本只有零散 `print`；`run_unlock.py::get` 返回 `EXC ...`；无错误码。
- **方案**：`errors.py` 统一错误码（每条含 title / cause / next_action），CLI 失败时打印：
  ```
  [NET-003] 管理网段走错网卡（默认路由被 USB 共享网络占用）
    detail     : ...
    cause      : ...
    next_action: ...
  ```
  同时 `logs/run.log` 人读、`logs/events.jsonl` 机读（AI 排障直接 grep 事件）；命令行提供 `--json`。

### P1-2 上传原子性与完整性

- **位置**：`ow_ssh.py::put`、`ax6ssh.py::put` 均 `cat > 目标路径` 直写。
- **方案**：见 P0-6 `.part + sha256 + mv`；失败重传时先 `rm -f` 残留 `.part`。

### P1-3 并发锁

- **位置**：无。
- **方案**：`state/.lock`（`O_CREAT|O_EXCL` + pid），冲突报 `LOCK-001` 并提示确认无进程后删锁。

### P1-4 配置外置 / 敏感信息

- **位置**：`ow_ssh.py` 硬编码 `192.168.1.1` 与明文 root 口令；`fix_hotspot_admin.ps1`/`.cmd` 硬编码 `C:\ax6-openwrt\logs\...`；`BACKUP.md`、`迁移到新笔记本.md` 含真实 PPPoE 账密、MAC、SN、口令。
- **方案**：`config/kit.config.json`（非密）+ `config/secrets.json`（密，`.gitignore` 排除）；脚本改为仓库相对路径；发布版文档只用占位符。

### P1-5 配置应用的幂等

- **位置**：原流程是手工在 LuCI/SSH 写 `uci` 再重启，重复执行会重复重启（每次约 30–40 s 断网）。
- **方案**：`s7` 先读 `network.wan.proto / username / wireless SSID`，一致则跳过写入直接验证 WAN；不一致才写 uci → `commit` → `reboot` → 等 `ifstatus wan.up`。

---

## P2（整理与长期质量）

| 编号 | 位置 | 问题 | 建议 |
|---|---|---|---|
| P2-1 | `unlock/mac_peer.rb`、`peer.rb`、`unlock/upstream/`、`ax6ssh.py`、`ow_ssh.py` | 存在多套同类脚本（Ruby/Python 多版本） | 保留一套 `legacy/` + 标注 deprecated；删除重复项 |
| P2-2 | `unlock/fix_hotspot_admin.ps1`、`hs_start.ps1` | 依赖 WinRT 移动热点 API；网卡定位可用 IP 特征 | 已改为按 IP 特征寻卡 + 相对路径 + 幂等防火墙规则；文档标注仅 Windows 10/11 |
| P2-3 | `RUNBOOK.md` | 仍写 `mtd13`、SSH 口令 `admin` 等与实测不一致的描述 | 本仓库 `docs/RUNBOOK.md` 已按实测修订 |
| P2-4 | 刷后配置 | IPv6、flow offload 等可选优化与核心步骤混写 | 改为配置项并在 evidence 记录最终值 |
| P2-5 | 测试 | 无测试 | `tests/test_state.py` 已覆盖状态机/锁/依赖；后续加 fake ubus/ssh 步骤测试 |

---

## 明确不做的事（保持流程与目标不变）

- 不更换 OpenWrt 版本、不换 target/profile、不改用 `squashfs-factory.ubi` 的 Web 刷写路线；
- 不引入第三方 U-Boot、不做分区扩容（mtd1/mtd7 不触碰）；
- 不引入额外的网络协议或依赖：全部走原流程已用到的 HTTP(80)、SSH(22)、ubus(80)。
