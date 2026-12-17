# redmi-ax6-openwrt-kit

**红米 AX6（RA69，高通 IPQ8071A）刷入 OpenWrt 24.10.8 的可断点续跑工具包**

> 面向「刷机中途断网 / 临时用手机 USB 共享网络救回连接」这类真实场景设计：
> 状态落盘、步骤门禁、设备实测对账（绝不重复刷入）、USB 共享网络识别与源地址绑定、结构化的失败原因提示。

---

## 它做什么（流程不变）

严格沿用 OpenWrt 官方 stock 布局刷法，**不改动目标系统与步骤顺序**，只在每一步外面加「状态机 + 对账 + 重试 + 校验 + 日志」：

```
前置（人工/半自动）                              本工具接管（ax6kit）
──────────────────────────────────────       ─────────────────────────────────────────
1.1.17 → 1.0.18 降级                             s0 物料校验（SHA256/大小/魔数）
   解锁 SSH（热点 + fake_peer + dhcp_peer）  →   s1 原厂 1.0.18 在线
   备份 PPPoE / WiFi / MAC（BACKUP.md）           s2 SSH 可登录
                                                 s3 备份 mtd / nvram / config
                                                 s4 写 initramfs 到非当前启动分区 + 切启动槽
                                                 s5 重启进入 initramfs（192.168.1.1）
                                                 s6 上传 sysupgrade → sysupgrade -T → sysupgrade -n
                                                 s7 重配 PPPoE / WiFi root 口令
                                                 s8 连通性验证（WAN / ping / DNS / 双频）
```

**不改的事**：不替换 U-Boot、不扩容分区、不动 mtd1/mtd7、不改变 OpenWrt 镜像来源与版本（24.10.8 `qualcommax/ipq807x` `redmi_ax6`）。

---

## 为什么有它（一次真实事故）

本次刷机中，`sysupgrade -n` 重启瞬间 SSH/HTTP 会话全部断开，会话端出现 `502 network unreachable`；
随后用 **手机 USB 共享网络** 恢复本机网络，再回到 `192.168.1.1` 继续完成剩余步骤。过程中暴露的问题：

| 问题 | 后果 |
|---|---|
| 没有断点状态记录 | 中断后不知道走到哪一步，存在重复 `ubiformat`、重复 `sysupgrade` 的风险 |
| 脚本无重试、无对账 | 断网被当成业务失败；已刷好的设备也可能被再次写入 |
| 硬编码网卡/地址/密码 | 换了机器、插了 USB 共享网卡就要改代码 |
| 不绑定源地址 | 多网卡（有线管理口 + USB 共享口）并存时，请求可能走错路 |
| 失败只打印 `EXC ...` | 无法区分「网络抖动可重试」与「真失败必须停」 |

对应改造详见 [`docs/CHANGE_PLAN.md`](docs/CHANGE_PLAN.md)（P0/P1/P2 优先级评估）与 [`docs/RECOVERY.md`](docs/RECOVERY.md)（断网恢复 SOP）。

---

## 仓库结构

```
redmi-ax6-openwrt-kit/
├── README.md                 本文件
├── AGENTS.md                 AI 执行说明：工具说明 / 命令清单 / 操作约束
├── LICENSE                  MIT
├── .gitignore               屏蔽真实配置、镜像、日志与状态
├── ax6kit/                   核心工具包（纯标准库 + paramiko）
│   ├── __main__.py / cli.py  命令行：status|next|run|reset-step|verify|netprobe
│   ├── state.py              断点状态机（state/state.json 原子写 + 进程锁）
│   ├── steps.py              s0..s8 各步骤实现（含对账、重试、校验）
│   ├── netprobe.py           网卡角色识别（管理口 / USB 共享 / 上行）、可达性探测
│   ├── sshx.py               旧 dropbear 兼容、源地址绑定、重试、带哈希校验上传
│   ├── ubus.py               OpenWrt ubus 封装（无 SSH 口令阶段的探测/设口令）
│   ├── httpc.py              最小 HTTP 客户端（可绑定源地址）
│   ├── verify.py             物料哈希/魔数校验
│   ├── config.py             配置加载
│   ├── logx.py               run.log + events.jsonl
│   └── errors.py             统一错误码（原因 + 下一步动作）
├── legacy/                   解锁/热点阶段脚本（原样保留 + 小修）
│   ├── run_unlock.py         让 AX6 连热点并触发取 token
│   ├── fake_peer.py          假对端（80/TCP，返回注入 token）
│   ├── dhcp_peer.py          极简 DHCP（67/UDP，只服务 AX6，发 169.254.31.2）
│   └── windows/              热点网卡 169.254.31.1、防火墙、开热点脚本
├── config/
│   ├── kit.config.example.json
│   └── secrets.example.json
├── docs/
│   ├── RUNBOOK.md            复现步骤（从开箱到上网）
│   ├── RECOVERY.md           断网 / USB 共享网络 / 断点续跑 SOP
│   ├── TROUBLESHOOTING.md    错误码与实战踩坑（1619/1646/1655/502…）
│   ├── COMMANDS.md           命令清单（本机 + 路由器内）
│   └── CHANGE_PLAN.md        脚本检查结论：按优先级的更新项
├── firmware/README.md        镜像下载与哈希（镜像本身不入库）
├── stock/README.md           原厂固件下载与哈希（不入库）
├── tests/test_state.py       状态机与锁的单元测试
├── state/.gitkeep            运行期状态（state.json）
└── logs/.gitkeep             运行期日志（run.log / events.jsonl）
```

---

## 环境要求

- Windows 10/11（`netprobe` 依赖系统自带 PowerShell 的 `Get-NetIPAddress` 等 cmdlet）
- Python 3.9+（仅需 `paramiko`：`pip install paramiko`）
- 一块有线网卡接路由器 LAN 口；无线网卡用于开移动热点（解锁阶段）
- 磁盘/网络：能放下 3 个镜像（约 42 MB）；刷机全程**不需要外网**

---

## 快速开始

```powershell
git clone <本仓库地址> C:\ax6-openwrt
cd C:\ax6-openwrt
pip install paramiko

# 1) 放置镜像（见 firmware/README.md、stock/README.md）
# 2) 准备配置
copy config\kit.config.example.json config\kit.config.json
copy config\secrets.example.json    config\secrets.json
notepad config\kit.config.json       # 填 SSID/WiFi 密码/root 口令/WAN MAC
notepad config\secrets.json          # 填 PPPoE 账密、后台口令、SSH 口令

# 3) 体检
python -m ax6kit verify
python -m ax6kit netprobe --target 192.168.31.1

# 4) 逐步执行（第一次建议先 --dry-run 看计划）
python -m ax6kit next --dry-run
python -m ax6kit next
python -m ax6kit status
```

完整流程（含降级、解锁 SSH）见 [`docs/RUNBOOK.md`](docs/RUNBOOK.md)。
中断/断网后继续见 [`docs/RECOVERY.md`](docs/RECOVERY.md)。

---

## 核心设计（和旧脚本的区别）

| 能力 | 旧脚本 | 本工具 |
|---|---|---|
| 断点 | 无，全靠人记 | `state/state.json`：每步 attempts / evidence / last_error，原子写 |
| 顺序门禁 | 无 | 依赖未完成直接 `FLASH-001` 拒绝 |
| 重复刷入 | 可能 | **先对账**：`192.168.1.1` 已是 OpenWrt 就不写 flash；已 squashfs 就不 sysupgrade |
| 网络异常 | 当业务结果继续走 | 统一重试+退避（SSH 3 次、上传校验不过重传、等待重启按 1-10 秒轮询） |
| USB 共享网络 | 无感知 | 识别 `usb_tether` 网卡；管理口按「在线 + 同网段」判定；HTTP/SSH 绑定源 IP；同网段冲突报 `NET-005` |
| 上传完整性 | 只比大小 | 先写 `.part` → `sha256sum` 比对 → `mv` 覆盖 |
| 失败原因 | `EXC ...` 字符串 | 统一错误码 + 原因 + 下一步动作（`docs/TROUBLESHOOTING.md`） |
| 并发保护 | 无 | `state/.lock`，重复启动报 `LOCK-001` |
| 日志 | print | `logs/run.log`（人读）+ `logs/events.jsonl`（机读/审计） |

---

## 安全与隐私

- **不要提交**：`config/secrets.json`、`config/kit.config.json`、`state/`、`logs/`、`backup/`、镜像与固件（`.gitignore` 已覆盖）。
- 本仓库不包含任何真实宽带账号、密码、SN、MAC 与 WiFi 口令；示例值均为占位符。
- PPPoE 账密、WAN MAC、后台口令属于敏感信息，请只保存在本机。
- 刷机有风险：断电/写错分区可能导致设备无法启动。回滚方案见 `docs/RUNBOOK.md` 第 8 节。

---

## 许可

MIT，见 [LICENSE](LICENSE)。OpenWrt 镜像版权归 OpenWrt 项目所有，小米原厂固件版权归小米公司所有，本仓库不转售、不内嵌镜像。
