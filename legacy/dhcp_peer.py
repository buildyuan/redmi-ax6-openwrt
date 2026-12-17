#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
极简 DHCP 服务器 —— 只服务 AX6（MAC 6a:64:4a:2d:b8:69）。

背景：AX6 的 extendwifi_connect 连上热点后先跑 DHCP。Windows 热点自带的
ICS DHCP 会发 192.168.137.x（导致 1646），且本机 67 端口监听会顺带收到
主路由各设备的 DHCP 请求，绝不能乱回。所以这里：
  - 只应答 AX6 那个 STA 网卡 MAC
  - 只 ACK 明确要 169.254.31.2 / 指定我们为 server-id 的 REQUEST
  - 租约 169.254.31.2/24，网关/ DNS 都是 169.254.31.1，广播回复
"""
import socket
import struct
import sys
import time

SERVER_IP = "169.254.31.1"
CLIENT_IP = "169.254.31.2"
MASK = "255.255.255.0"
ALLOW_MAC = "6a:64:4a:2d:b8:69"


def ip2b(s):
    return socket.inet_aton(s)


def macstr(b):
    return ":".join("%02x" % x for x in b[:6])


def parse(pkt):
    if len(pkt) < 240:
        return None
    op, htype, hlen, hops, xid, secs, flags = struct.unpack("!BBBBIHH", pkt[:12])
    if op != 1 or pkt[236:240] != b"\x63\x82\x53\x63":
        return None
    chaddr = pkt[28:44]
    opts = {}
    i = 240
    while i < len(pkt):
        code = pkt[i]
        if code == 255:
            break
        if code == 0:
            i += 1
            continue
        ln = pkt[i + 1]
        opts[code] = pkt[i + 2:i + 2 + ln]
        i += 2 + ln
    return {"xid": xid, "flags": flags, "chaddr": chaddr, "opts": opts,
            "mtype": opts.get(53, b"\x00")[0]}


def build_reply(req, msg_type):
    out = bytearray(236)
    out[0] = 2
    out[1] = 1
    out[2] = 6
    out[3] = 0
    out[4:8] = struct.pack("!I", req["xid"])
    out[10:12] = struct.pack("!H", 0x8000)
    out[16:20] = ip2b(CLIENT_IP)
    out[28:44] = req["chaddr"]
    opts = bytearray()
    opts += bytes([53, 1, msg_type])
    opts += bytes([54, 4]) + ip2b(SERVER_IP)
    opts += bytes([51, 4]) + struct.pack("!I", 3600)
    opts += bytes([1, 4]) + ip2b(MASK)
    opts += bytes([3, 4]) + ip2b(SERVER_IP)
    opts += bytes([6, 4]) + ip2b(SERVER_IP)
    opts += bytes([58, 4]) + struct.pack("!I", 1800)
    opts += bytes([59, 4]) + struct.pack("!I", 3150)
    opts += b"\xff"
    return bytes(out) + b"\x63\x82\x53\x63" + bytes(opts)


def opt_ip(req, code):
    v = req["opts"].get(code)
    if v and len(v) == 4:
        return socket.inet_ntoa(v)
    return "-"


def log(msg):
    print(time.strftime("%H:%M:%S ") + msg, flush=True)


def main():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    s.bind(("0.0.0.0", 67))
    log("DHCP 监听 0.0.0.0:67  只服务 AX6 %s -> 租约 %s gw %s" % (ALLOW_MAC, CLIENT_IP, SERVER_IP))
    while True:
        try:
            pkt, addr = s.recvfrom(2048)
        except Exception as e:
            log("recv err: %s" % e)
            continue
        req = parse(pkt)
        if not req:
            continue
        mac = macstr(req["chaddr"])
        if mac.lower() != ALLOW_MAC:
            continue  # 主路由下其他设备的 DHCP 一概不理
        mt = req["mtype"]
        if mt == 1:
            reply = build_reply(req, 2)
            log("DISCOVER %s -> OFFER %s" % (mac, CLIENT_IP))
        elif mt == 3:
            req_ip = opt_ip(req, 50)
            sid = opt_ip(req, 54)
            log("REQUEST  %s opt50=%s opt54=%s" % (mac, req_ip, sid))
            if req_ip not in ("-", CLIENT_IP) or sid not in ("-", SERVER_IP):
                log("  忽略：该 REQUEST 不是冲我们的租约来的")
                continue
            reply = build_reply(req, 5)
            log("   -> ACK %s" % CLIENT_IP)
        else:
            continue
        for dst in ("255.255.255.255", "169.254.31.255"):
            try:
                s.sendto(reply, (dst, 68))
            except Exception as e:
                log("  send %s err: %s" % (dst, e))


if __name__ == "__main__":
    main()
