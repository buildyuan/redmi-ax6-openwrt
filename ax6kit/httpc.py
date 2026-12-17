# -*- coding: utf-8 -*-
"""最小 HTTP 客户端：支持绑定源地址、超时、返回结构化结果。"""

import http.client
import json
from typing import Dict, Optional, Tuple

from .errors import KitError


def request(host: str, port: int, method: str, path: str,
            body: Optional[bytes] = None, headers: Optional[Dict[str, str]] = None,
            timeout: float = 10.0, source_ip: Optional[str] = None) -> Tuple[int, Dict[str, str], bytes]:
    conn = http.client.HTTPConnection(
        host, port, timeout=timeout,
        source_address=(source_ip, 0) if source_ip else None,
    )
    try:
        conn.request(method, path, body=body, headers=headers or {})
        resp = conn.getresponse()
        data = resp.read()
        return resp.status, dict(resp.getheaders()), data
    except (TimeoutError, OSError, http.client.HTTPException) as e:
        raise KitError("NET-002", f"{method} http://{host}:{port}{path} 失败: {type(e).__name__}: {e}",
                       next_action="确认网线/管理口地址正确；设备重启后等 30-60 秒再重试同一命令。")
    finally:
        conn.close()


def get_text(host: str, port: int, path: str, timeout: float = 10.0,
             source_ip: Optional[str] = None) -> str:
    st, _, data = request(host, port, "GET", path, timeout=timeout, source_ip=source_ip)
    if st != 200:
        raise KitError("NET-004", f"GET {path} -> HTTP {st}, body[:120]={data[:120]!r}")
    return data.decode("utf-8", errors="replace")


def get_json(host: str, port: int, path: str, timeout: float = 10.0,
             source_ip: Optional[str] = None):
    return json.loads(get_text(host, port, path, timeout=timeout, source_ip=source_ip))
