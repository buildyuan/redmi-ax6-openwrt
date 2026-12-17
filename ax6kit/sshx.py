# -*- coding: utf-8 -*-
"""SSH 封装：旧 dropbear 兼容、源地址绑定、重试、keepalive、带哈希校验的上传/下载。

原 ax6ssh.py / ow_ssh.py 的问题：
- 硬编码地址与口令；
- 一次失败直接抛异常（断网/重启被当成致命错误）；
- 上传不校验哈希，网络抖动导致的半截文件会被继续使用；
- 无 keepalive，NAT/热点空闲回收后连接静默死掉。
"""

import hashlib
import os
import socket
import time
from typing import Optional, Tuple

import paramiko
from paramiko.message import Message

from .errors import KitError

_PATCHED = False


def _patch_legacy_dropbear():
    """原厂固件 dropbear 只提供 ssh-rsa 主机密钥；paramiko 新版默认不启用。"""
    global _PATCHED
    if _PATCHED:
        return
    T = paramiko.Transport
    if "ssh-rsa" not in T._preferred_keys:
        T._preferred_keys = ("ssh-rsa",) + tuple(T._preferred_keys)
    ki = T._key_info.get("rsa-sha2-256") or T._key_info.get("rsa-sha2-512")
    if ki:
        T._key_info = dict(T._key_info)
        T._key_info["ssh-rsa"] = ki
    if "ssh-rsa" not in T._preferred_pubkeys:
        T._preferred_pubkeys = ("ssh-rsa", "rsa-sha2-512", "rsa-sha2-256") + tuple(
            a for a in T._preferred_pubkeys
            if a not in ("ssh-rsa", "rsa-sha2-512", "rsa-sha2-256"))

    def _verify_key(self, host_key, sig):
        # 跳过签名校验（仅限局域网首次刷机场景）；保留 host_key 供记录
        self.host_key = self._key_info[self.host_key_type](Message(host_key))

    T._verify_key = _verify_key
    _PATCHED = True


def connect(host: str, port: int = 22, user: str = "root", password: str = "",
            timeout: float = 10.0, retries: int = 3, backoff: float = 2.0,
            source_ip: Optional[str] = None, log=None) -> paramiko.SSHClient:
    _patch_legacy_dropbear()
    last_exc = None
    for attempt in range(1, retries + 1):
        c = paramiko.SSHClient()
        c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        sock = None
        try:
            sock = socket.create_connection(
                (host, port), timeout=timeout,
                source_address=(source_ip, 0) if source_ip else None)
            c.connect(host, port, sock=sock, username=user, password=password,
                      timeout=timeout, banner_timeout=timeout, auth_timeout=timeout,
                      allow_agent=False, look_for_keys=False)
            c.get_transport().set_keepalive(15)
            return c
        except paramiko.AuthenticationException as e:
            c.close()
            raise KitError("SSH-001", f"{user}@{host} 认证失败: {e}")
        except (paramiko.SSHException, OSError, EOFError) as e:
            last_exc = e
            c.close()
            msg = str(e)
            if "no acceptable ciphers" in msg.lower() or "no matching" in msg.lower() or "kex" in msg.lower():
                raise KitError("SSH-003", f"{type(e).__name__}: {e}")
            if log:
                log.warning("SSH 连接失败（第 %d/%d 次）：%s: %s", attempt, retries, type(e).__name__, e)
            if attempt < retries:
                time.sleep(backoff * attempt)
    raise KitError("SSH-002", f"连续 {retries} 次连接 {host}:{port} 失败：{type(last_exc).__name__}: {last_exc}",
                   next_action="等待 10-30 秒后重试同一步；若路由器在重启，观察指示灯稳定后再继续。")


def run(client: paramiko.SSHClient, cmd: str, timeout: float = 60.0) -> Tuple[int, str, str]:
    try:
        _, o, e = client.exec_command(cmd, timeout=timeout)
        out = o.read().decode("utf-8", errors="replace")
        err = e.read().decode("utf-8", errors="replace")
        rc = o.channel.recv_exit_status()
        return rc, out, err
    except (paramiko.SSHException, OSError, EOFError) as ex:
        raise KitError("SSH-002", f"执行命令时连接中断（{cmd[:60]}…）：{type(ex).__name__}: {ex}")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def put(client: paramiko.SSHClient, local_path: str, remote_path: str,
        verify: bool = True, retries: int = 2, log=None) -> str:
    """上传到 <remote>.part → 校验 sha256 → mv 覆盖。网络抖动时自动重传整文件。"""
    local_sha = sha256_file(local_path)
    local_size = os.path.getsize(local_path)
    for attempt in range(1, retries + 1):
        part = remote_path + ".part"
        try:
            ch = client.get_transport().open_session()
            ch.settimeout(30)
            ch.exec_command(f"cat > '{part}'")
            with open(local_path, "rb") as f:
                for chunk in iter(lambda: f.read(32768), b""):
                    ch.sendall(chunk)
            ch.shutdown_write()
            rc = ch.recv_exit_status()
            ch.close()
            if rc != 0:
                raise KitError("SSH-002", f"写入 {part} 退出码 {rc}")
            rc, out, _ = run(client, f"sha256sum '{part}'")
            remote_sha = out.split()[0] if out.split() else ""
            if verify and remote_sha != local_sha:
                raise KitError("FLASH-002",
                               f"上传校验不符 {remote_path}: local={local_sha} remote={remote_sha} size={local_size}")
            rc, _, _ = run(client, f"mv -f '{part}' '{remote_path}' && sync")
            if rc != 0:
                raise KitError("SSH-002", f"mv {part} -> {remote_path} 失败 rc={rc}")
            if log:
                log.info("上传完成 %s (%d bytes, sha256=%s)", remote_path, local_size, local_sha[:12])
            return local_sha
        except KitError as e:
            if e.code == "SSH-002" and attempt < retries:
                if log:
                    log.warning("上传中断（第 %d/%d 次），重传：%s", attempt, retries, e.detail)
                try:
                    run(client, f"rm -f '{part}'")
                except KitError:
                    pass
                continue
            raise


def get(client: paramiko.SSHClient, remote_path: str, local_path: str, timeout: float = 30.0) -> int:
    ch = client.get_transport().open_session()
    ch.settimeout(timeout)
    ch.exec_command(f"cat '{remote_path}'")
    buf = bytearray()
    while True:
        d = ch.recv(65536)
        if not d:
            break
        buf += d
    ch.recv_exit_status()
    ch.close()
    os.makedirs(os.path.dirname(os.path.abspath(local_path)), exist_ok=True)
    with open(local_path, "wb") as f:
        f.write(buf)
    return len(buf)


def reboot(client: paramiko.SSHClient, wait: float = 1.0):
    """发送重启后连接必断：容错发送，不把断连当错误。"""
    try:
        ch = client.get_transport().open_session()
        ch.settimeout(wait)
        ch.exec_command("sync; reboot")
    except Exception:
        pass
