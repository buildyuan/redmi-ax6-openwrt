# -*- coding: utf-8 -*-
"""命令行入口：python -m ax6kit <status|next|run|reset-step|verify|netprobe>"""

import argparse
import json
import os
import sys

from . import config, netprobe, steps, verify
from .errors import KitError
from .logx import EventLog, setup_logging
from .state import FlashState, STEP_IDS, STEP_TITLE, StateLock

DEFAULT_ROOT = os.environ.get("AX6KIT_ROOT", os.getcwd())


def _build_ctx(args, need_state=True):
    root = os.path.abspath(args.root)
    cfg, sec = config.load(root, args.config, args.secrets)
    log = setup_logging(os.path.join(root, "logs"))
    st_path = os.path.join(root, "state", "state.json")
    state = FlashState.load(st_path)
    events = EventLog(os.path.join(root, "logs", "events.jsonl"))
    return steps.Ctx(root=root, cfg=cfg, secrets=sec, state=state, log=log,
                     events=events, dry_run=getattr(args, "dry_run", False))


def _print_status(ctx, as_json: bool):
    summary = ctx.state.summary()
    cur = ctx.state.current_step()
    if as_json:
        print(json.dumps({"current_step": cur, "steps": summary}, ensure_ascii=False, indent=2))
        return
    print("\n step                    status    attempts  finished_at")
    print(" " + "-" * 78)
    for s in summary:
        mark = {"done": "OK ", "pending": "-- ", "active": ".. ", "failed": "XX "}.get(s["status"], "?  ")
        print(f" {mark}{s['id']:<22} {s['status']:<9} {s['attempts']:<9} {s['finished_at'] or ''}")
        if s["status"] == "failed" and s["last_error"]:
            e = s["last_error"]
            print(f"      └ [{e.get('code')}] {e.get('title')}: {str(e.get('detail'))[:110]}")
        if s["status"] == "done" and s["evidence"]:
            ev = {k: v for k, v in s["evidence"].items() if k in
                  ("version", "rootfs_type", "reconciled", "mtd", "partition", "wan_ip")}
            if ev:
                print(f"      └ evidence: {ev}")
    print()
    if cur:
        print(f" 下一步：python -m ax6kit next          （当前 {cur}：{STEP_TITLE[cur]}）")
    else:
        print(" 全部步骤已完成。可重复执行 status / verify 复核。")


def cmd_status(args):
    ctx = _build_ctx(args)
    _print_status(ctx, args.json)


def cmd_verify(args):
    root = os.path.abspath(args.root)
    results = verify.verify_assets(root)
    ok = all(r["ok"] for r in results)
    if args.json:
        print(json.dumps(results, ensure_ascii=False, indent=2))
    else:
        for r in results:
            print(("  [OK]   " if r["ok"] else "  [FAIL] ") + r["file"]
                  + ("" if r["ok"] else " -> " + "; ".join(r["problems"])))
    sys.exit(0 if ok else 1)


def cmd_netprobe(args):
    root = os.path.abspath(args.root)
    rep = netprobe.diagnose(args.target, args.port)
    if args.json:
        print(json.dumps(rep, ensure_ascii=False, indent=2))
    else:
        print(f"target={rep['target']}:{rep['port']} reachable={rep['reachable']} source_ip={rep['source_ip']}")
        print("adapters:")
        for a in rep["adapters"]:
            gw = f" gw={a['gateway']} ifmetric={a['if_metric']}" if a["gateway"] else ""
            print(f"  - [{a['kind']:<10}] {a['name']:<14} {a['ip']}/{a['prefix']:<3} {a['desc'][:46]}{gw}")
        for w in rep["warnings"]:
            print(f"  WARN {w['code']}: {w['msg']}")
        for e in rep["errors"]:
            print(f"  ERR  {e['code']}: {e['msg']}")
    sys.exit(0 if rep["reachable"] else 2)


def _run_with_lock(ctx, step, force):
    lock = StateLock(os.path.join(ctx.root, "state", ".lock"))
    with lock:
        return steps.execute(ctx, step, force=force)


def cmd_run(args):
    ctx = _build_ctx(args)
    if args.step not in STEP_IDS:
        raise SystemExit(f"未知步骤：{args.step}；可选：{', '.join(STEP_IDS)}")
    try:
        ctx.log.debug("netprobe 诊断（run %s）", args.step)
        _run_with_lock(ctx, args.step, args.force)
    except KitError as e:
        ctx.log.error("\n%s", e.render())
        sys.exit(1)
    _print_status(ctx, False)


def cmd_next(args):
    ctx = _build_ctx(args)
    step = ctx.state.current_step()
    if not step:
        ctx.log.info("全部步骤已完成。")
        _print_status(ctx, False)
        return
    if ctx.state.status(step) == "failed":
        ctx.log.info("当前步骤 %s 上次失败，本次为第 %d 次尝试。", step,
                     ctx.state.data["steps"][step]["attempts"] + 1)
    try:
        _run_with_lock(ctx, step, args.force)
    except KitError as e:
        ctx.log.error("\n%s", e.render())
        sys.exit(1)
    _print_status(ctx, False)


def cmd_reset(args):
    ctx = _build_ctx(args)
    if args.step not in STEP_IDS:
        raise SystemExit(f"未知步骤：{args.step}")
    if not args.yes:
        raise SystemExit(f"重置步骤 {args.step} 会使其变为 pending；确认请加 --yes")
    ctx.state.reset_step(args.step, args.reason)
    if args.with_downstream:
        ctx.state.mark_deps_pending_if_skipped(args.step)
    ctx.log.warning("步骤 %s 已重置为 pending（原因：%s）；下游%s", args.step,
                    args.reason or "-", "已一并重置" if args.with_downstream else "保持不变")
    _print_status(ctx, False)


def main(argv=None):
    p = argparse.ArgumentParser(prog="ax6kit", description="红米 AX6 (RA69) OpenWrt 刷机断点续跑工具")
    p.add_argument("--root", default=DEFAULT_ROOT, help="仓库/工作目录（含 config、firmware、state、logs）")
    p.add_argument("--config", default=None, help="默认 <root>/config/kit.config.json")
    p.add_argument("--secrets", default=None, help="默认 <root>/config/secrets.json")

    sub = p.add_subparsers(dest="cmd", required=True)

    sp = sub.add_parser("status", help="查看断点状态（只读）")
    sp.add_argument("--json", action="store_true")
    sp.set_defaults(func=cmd_status)

    sp = sub.add_parser("verify", help="仅校验本地物料（只读）")
    sp.add_argument("--json", action="store_true")
    sp.set_defaults(func=cmd_verify)

    sp = sub.add_parser("netprobe", help="网络体检：管理口 / USB 共享网络 / 可达性（只读）")
    sp.add_argument("--target", default="192.168.1.1")
    sp.add_argument("--port", type=int, default=80)
    sp.add_argument("--json", action="store_true")
    sp.set_defaults(func=cmd_netprobe)

    for name, fn, helptext in (("run", cmd_run, "执行指定步骤（带前置门禁；可 --dry-run）"),
                               ("next", cmd_next, "执行最早的未完成步骤（断点续跑入口）")):
        sp = sub.add_parser(name, help=helptext)
        if name == "run":
            sp.add_argument("--step", required=True, choices=STEP_IDS)
        sp.add_argument("--force", action="store_true", help="已完成也重跑（内部仍会先对账，不会重复写 flash）")
        sp.add_argument("--dry-run", action="store_true", help="只打印将要做什么，不改状态、不碰设备")
        sp.set_defaults(func=fn)

    sp = sub.add_parser("reset-step", help="显式把某步重置为 pending（需 --yes）")
    sp.add_argument("--step", required=True, choices=STEP_IDS)
    sp.add_argument("--reason", default="")
    sp.add_argument("--with-downstream", action="store_true", help="一并重置其下游步骤")
    sp.add_argument("--yes", action="store_true")
    sp.set_defaults(func=cmd_reset)

    args = p.parse_args(argv)
    try:
        args.func(args)
    except KitError as e:
        print(e.render(), file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
