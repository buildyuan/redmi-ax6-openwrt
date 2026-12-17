# stock/ —— 原厂固件（解锁前置降级 + 救砖用，不入库）

| 文件 | 字节 | MD5 | 用途 |
|---|---|---|---|
| `miwifi_ra69_firmware_45a77_1.0.18.bin` | 29361084 | `148b1ba175a445166990ec1755445a77` | 从 1.1.17 降级到 1.0.18 以解锁 SSH；MIWIFIRepairTool 救砖 |

下载地址：

https://cdn.cnbj1.fds.api.mi-img.com/xiaoqiang/rom/ra69/miwifi_ra69_firmware_45a77_1.0.18.bin

校验（PowerShell）：

```powershell
certutil -hashfile stock\miwifi_ra69_firmware_45a77_1.0.18.bin MD5
# 期望 148b1ba175a445166990ec1755445a77
```

> 1.1.17 → 1.0.18 的降级步骤与解锁步骤见 `docs/RUNBOOK.md` 第 2、3 节；本仓库的自动步骤从「已降级到 1.0.18」开始接管（`s1_stock_ready`）。
