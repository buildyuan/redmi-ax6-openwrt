#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
红米 AX6 (RA69) 解锁 SSH —— 主控脚本（在能连到 192.168.31.1 的电脑上跑）

前提：
  热点已开启，热点网卡静态 IP = 169.254.31.1/24，
  并且 fake_peer.py（80/TCP）与 dhcp_peer.py（67/UDP）都在运行。

用法：
  python run_unlock.py --ssid HOTSPOT_SSID --password HOTSPOT_PWD --pwd 后台口令

相对旧版改进：
  - --host 可指定（默认 192.168.31.1），登录带 3 次重试；
  - 业务返回值与网络异常区分开（网络异常不冒充业务成功）；
  - 轮询 22 端口从 6 次延长到 12 次（约 60s），更耐热点抖动；
  - 提示语改为真实机制：解锁后 SSH 口令为 SN 派生（见 docs/RUNBOOK.md），不是 admin。
"""
import argparse
import hashlib
import json
import random
import socket
import sys
import time
import urllib.parse
import urllib.request

KEY = "a2ffa5c9be07488bbb04a3a47d3c5f6a"   # 前端 JS 里的硬编码 key，用于口令散列
BASE = "http://192.168.31.1"


class NetError(RuntimeError):
    pass


def sha1(s):
    return hashlib.sha1(s.encode()).hexdigest()


def _http(url, data=None, timeout=15):
    try:
        req = urllib.request.Request(url, data=data)
        return urllib.request.urlopen(req, timeout=timeout).read().decode("utf-8", "replace")
    except Exception as e:  # noqa
        raise NetError(f"{type(e).__name__}: {e}") from e


def login(base, pwd, retries=3):
    for attempt in range(1, retries + 1):
        nonce = f"0_fc:9d:05:74:16:07_{int(time.time())}_{random.randint(0, 9999)}"
        hashed = sha1(nonce + sha1(pwd + KEY))
        data = urllib.parse.urlencode(
            {"username": "admin", "password": hashed, "logtype": 2, "nonce": nonce}
        ).encode()
        try:
            rsp = json.loads(_http(f"{base}/cgi-bin/luci/api/xqsystem/login", data=data))
        except NetError as e:
            if attempt < retries:
                print(f"      登录网络错误（第 {attempt}/{retries} 次）：{e}，2 秒后重试")
                time.sleep(2)
                continue
            raise
        if rsp.get("code") != 0:
            sys.exit(f"登录失败（业务错误，通常是口令不对）：{rsp}")
        return rsp["token"]


def get(base, stok, path, timeout=90):
    """返回 (ok, payload_text)。网络异常 ok=False，由调用者决定是否继续/提示。"""
    url = f"{base}/cgi-bin/luci/;stok={stok}/api/{path}"
    try:
        return True, _http(url, timeout=timeout)
    except NetError as e:
        return False, f"NETWORK_ERROR {e}"


def port_open(host, port):
    s = socket.socket()
    s.settimeout(3)
    try:
        s.connect((host, port))
        return True
    except Exception:
        return False
    finally:
        s.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="192.168.31.1")
    ap.add_argument("--ssid", required=True, help="热点名称")
    ap.add_argument("--password", required=True, help="热点密码")
    ap.add_argument("--pwd", required=True, help="AX6 后台管理口令")
    ap.add_argument("--admin-user", default="root")
    ap.add_argument("--admin-pass", default="admin")
    args = ap.parse_args()
    base = f"http://{args.host}"

    print("[1/4] 登录 AX6 取 stok ...")
    stok = login(base, args.pwd)
    print("      stok =", stok)

    # Redmi AX6/AX3000 用 misystem/extendwifi_connect（xqsystem/extendwifi_connect_inited_router 是 AX6000/AX9000 的）
    q = urllib.parse.urlencode({"ssid": args.ssid, "password": args.password})
    print("[2/4] 让 AX6 连热点（misystem/extendwifi_connect）...")
    ok, txt = get(base, stok, f"misystem/extendwifi_connect?{q}", timeout=120)
    print("      " + txt)
    if not ok:
        sys.exit("      网络错误，AX6 可能已切走 Wi-Fi；确认本机有线仍连 AX6，然后重跑本脚本。")

    print("[3/4] 单独补一次 oneclick_get_remote_token ...")
    q2 = urllib.parse.urlencode(
        {"username": args.admin_user, "password": args.admin_pass, "nonce": "xxx"})
    ok, txt = get(base, stok, f"xqsystem/oneclick_get_remote_token?{q2}", timeout=120)
    print("      " + txt)

    print("[4/4] 轮询 22 端口（最多约 60 秒）...")
    for i in range(12):
        time.sleep(5)
        if port_open(args.host, 22):
            print("\n>>> SSH 已开启：ssh -oHostKeyAlgorithms=+ssh-rsa root@%s"
                  "（口令为 SN 派生，见 docs/RUNBOOK.md 第 3 节）" % args.host)
            return
        print(f"      第 {i + 1} 次探测：22 关闭")
    print("\n>>> 22 仍未开：看 fake_peer.py 是否打印「命中」；"
          "再查热点网卡 169.254.31.1、80/TCP 与 67/UDP 放行、ICS DHCP 是否被拦（见 docs/TROUBLESHOOTING.md 的 1646）。")


if __name__ == "__main__":
    main()
