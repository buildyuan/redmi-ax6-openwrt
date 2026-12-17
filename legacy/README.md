# legacy/ —— 解锁 SSH 与 Windows 热点阶段脚本

流程上位于 `s1_stock_ready` 与 `s2_ssh_unlocked` 之间：把原厂 1.0.18 的 22 端口「解锁」，
之后 `ax6kit` 才能接管（`s2` 会验证 22 可登录）。

| 文件 | 运行位置 | 作用 |
|---|---|---|
| `run_unlock.py` | 笔记本（有线连 AX6，`192.168.31.1` 可达） | 登录后台取 stok → `misystem/extendwifi_connect` 让 AX6 连热点 → `oneclick_get_remote_token` → 轮询 22 |
| `fake_peer.py` | 同一台笔记本（管理员，监听 80/TCP） | 假对端：对 AX6 的 token 请求返回注入命令（开 ssh_en、设 dropbear、写入 ssh 密码） |
| `dhcp_peer.py` | 同一台笔记本（管理员，监听 67/UDP） | 极简 DHCP：只服务 AX6 的 STA MAC，发 `169.254.31.2/24`、网关 `169.254.31.1` |
| `windows/fix_hotspot_admin.cmd` / `.ps1` | 同一台笔记本（**右键以管理员身份运行**） | 把移动热点虚拟网卡固定为 `169.254.31.1/24`；放行 80/TCP、67/UDP；放行来自 `169.254.31.2` 的全部入站；**拦截 ICS 自带 DHCP 应答（防 1646）** |
| `windows/hs_start.ps1` / `hs_test.ps1` | 笔记本 | 以固定 SSID/密码开启移动热点；查看热点状态与客户端数 |

## 顺序（详见 docs/RUNBOOK.md 第 3 节）

```powershell
# 0) 管理员：配置热点虚拟网卡与防火墙（只需一次，可重复执行）
legacy\windows\fix_hotspot_admin.cmd

# 1) 管理员：开启固定 SSID 的移动热点，并确认状态
powershell -NoProfile -ExecutionPolicy Bypass -File legacy\windows\hs_start.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File legacy\windows\hs_test.ps1

# 2) 分别开两个窗口：假对端 80 与 DHCP 67
python legacy\fake_peer.py
python legacy\dhcp_peer.py

# 3) 触发解锁（本机有线连 AX6）
python legacy\run_unlock.py --ssid <SHARE_SSID> --password <SHARE_PWD> --pwd <后台口令>

# 4) 验收：交给 ax6kit
python -m ax6kit next        # 若当前在 s2，会验证 22 可登录
```

## 与原版相比的改动

- `windows/fix_hotspot_admin.ps1` / `.cmd`：去掉 `C:\ax6-openwrt\...` 绝对路径，改为相对仓库根目录；
- `run_unlock.py`：`--host` 可配；登录 3 次重试；网络异常与业务返回分离；22 轮询延长至约 60 秒；提示语改为真实 SSH 口令来源（SN 派生）；
- `fake_peer.py` / `dhcp_peer.py` / `hs_*.ps1`：未改动。

## 已知限制（属于规范/设计层面，见 docs/CHANGE_PLAN.md P2）

- 需要 Windows「移动热点」且无线网卡支持承载网络（`netsh wlan show drivers` 中「支持的承载网络: 是」）；
- 热点虚拟网卡名（本地连接* 2）随系统语言/版本变化，脚本按 IP 特征（`192.168.137.x` / `169.254.31.1`）定位而不是按名称。
