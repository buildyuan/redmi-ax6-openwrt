# firmware/ —— OpenWrt 官方镜像（不入库，请自行下载）

目标：**OpenWrt 24.10.8** `qualcommax/ipq807x`，profile `redmi_ax6`。

下载地址（官方）：

- https://downloads.openwrt.org/releases/24.10.8/targets/qualcommax/ipq807x/
- 镜像站（更快）：https://mirrors.ustc.edu.cn/openwrt/releases/24.10.8/targets/qualcommax/ipq807x/

把以下 4 个文件放进本目录（不要改名）：

| 文件 | 字节 | SHA256 |
|---|---|---|
| `openwrt-24.10.8-qualcommax-ipq807x-redmi_ax6-initramfs-factory.ubi` | 14024704 | `8884693025b2e7d88742bf1337738455be9770c9045ac49a401489fe3d0708e0` |
| `openwrt-24.10.8-qualcommax-ipq807x-redmi_ax6-squashfs-sysupgrade.bin` | 12738854 | `e2572550abe652dca786a29fdb516e973185c18abfbaf5f09bc298114d36b807` |
| `openwrt-24.10.8-qualcommax-ipq807x-redmi_ax6-squashfs-factory.ubi`（备用） | 13500416 | `6a41fd36750689a1183b8a26f0942c91c0edf18f45f356dde855ce2b44f0396c` |
| `sha256sums`（官方清单原件） | — | — |

校验：

```bash
python -m ax6kit verify
```

> 不要使用任何 `mediatek/filogic`（AX6000，RB06）的镜像；那是另一个机型，刷入即变砖。
