# -*- coding: utf-8 -*-
"""配置加载：config/kit.config.json（可入库）+ config/secrets.json（不入库）。"""

import json
import os
from typing import Any, Dict, Tuple

from .errors import KitError


def _read_json(path: str) -> Dict[str, Any]:
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        raise KitError("CFG-001", f"缺少配置文件：{path}（请从同名 *.example.json 复制后填写）")
    except json.JSONDecodeError as e:
        raise KitError("CFG-001", f"{path} 不是合法 JSON：{e}")


def load(root: str, cfg_path: str = None, sec_path: str = None) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    cfg_path = cfg_path or os.path.join(root, "config", "kit.config.json")
    sec_path = sec_path or os.path.join(root, "config", "secrets.json")
    cfg = _read_json(cfg_path)
    sec = _read_json(sec_path)
    # 缺省值补齐
    cfg.setdefault("timeouts", {})
    for k, v in (("probe_s", 20), ("reboot_wait_s", 180), ("sysupgrade_wait_s", 300),
                 ("wan_wait_s", 120)):
        cfg["timeouts"].setdefault(k, v)
    return cfg, sec
