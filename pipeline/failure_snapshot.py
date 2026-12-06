# -*- coding: utf-8 -*-
"""失败现场快照 + replay —— 把每次事故变成可复现的回归用例。

run_all.py 在阶段 FAIL 时自动调用 capture(); 快照保存:
  - features.json / spec.json / brief.json (输入)
  - qa_report.json / preflight_report.json (判定)
  - 当前成图 PNG 缩略图(若存在)
  - manifest.json (失败阶段、退出码、规格 hash、复现命令)
之后可用:
  python pipeline/failure_snapshot.py --list
  python pipeline/failure_snapshot.py --replay <run_id>   # 重跑质检判定
  python pipeline/failure_snapshot.py --replay <run_id> --promote  # 写入 selftest 用例

用例自动被 pipeline/selftest.py 发现, 因此"踩过的坑"不再依赖人记得补。
"""
from __future__ import print_function

import argparse
import glob
import json
import os
import shutil
import sys
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import config

ROOT = config.ROOT
FAIL_DIR = os.path.join(ROOT, "failures")
CASES_DIR = os.path.join(HERE, "selftest_cases")


def _copy(src, dst):
    if os.path.exists(src):
        shutil.copy2(src, dst)
        return True
    return False


def capture(stage, script, exit_code, note=""):
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    run_id = f"{ts}_{script.replace('.py', '')}"
    dest = os.path.join(FAIL_DIR, run_id)
    os.makedirs(dest, exist_ok=True)

    saved = []
    for rel in ("data/brief.json", "data/spec.json", "data/features.json",
                "data/preflight_report.json", "output/qa_report.json"):
        if _copy(os.path.join(ROOT, rel), os.path.join(dest, os.path.basename(rel))):
            saved.append(rel)

    # 缩略图: 只存尺寸较小的 PNG, 避免快照膨胀
    try:
        from PIL import Image
        for p in glob.glob(os.path.join(config.OUTPUT_DIR, "*.png"))[:2]:
            im = Image.open(p).convert("RGB")
            im.thumbnail((480, 320))
            im.save(os.path.join(dest, os.path.basename(p)))
            saved.append(p.replace(ROOT, "."))
    except Exception:                                # noqa: BLE001
        pass

    spec = config.SPEC
    manifest = {"run_id": run_id, "at": ts, "stage": stage, "script": script,
                "exit_code": exit_code, "note": note,
                "spec_hash": spec.get("spec_hash"), "chart_no": spec["chart_no"],
                "title": spec["title"], "saved": saved,
                "replay": f"python pipeline/failure_snapshot.py --replay {run_id}"}
    with open(os.path.join(dest, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)
    print(f"[snapshot] 失败现场 -> {dest.replace(ROOT, '.')}")
    return manifest


def list_cases():
    if not os.path.isdir(FAIL_DIR):
        return []
    out = []
    for d in sorted(os.listdir(FAIL_DIR), reverse=True):
        p = os.path.join(FAIL_DIR, d, "manifest.json")
        if os.path.exists(p):
            with open(p, encoding="utf-8") as f:
                out.append(json.load(f))
    return out


def replay(run_id, promote=False):
    dest = os.path.join(FAIL_DIR, run_id)
    mp = os.path.join(dest, "manifest.json")
    if not os.path.exists(mp):
        print(f"[replay] 找不到快照: {run_id}")
        return 2
    m = json.load(open(mp, encoding="utf-8"))
    fp = os.path.join(dest, "features.json")
    if not os.path.exists(fp):
        print("[replay] 快照里没有 features.json, 无法回放判定")
        return 2
    model = json.load(open(fp, encoding="utf-8"))
    import qa_check
    checks, summary = qa_check.run_checks(model)
    print(f"[replay] {run_id} | {m['stage']} | "
          f"PASS {summary['PASS']} / WARN {summary['WARN']} / FAIL {summary['FAIL']}")
    for c in checks:
        if c["level"] == "FAIL":
            print(f"  ✗ {c['id']} {c['name']}: {c['message']}")

    if promote:
        os.makedirs(CASES_DIR, exist_ok=True)
        case = {"id": run_id, "from_stage": m["stage"], "expect_fail":
                [c["id"] for c in checks if c["level"] == "FAIL"]}
        with open(os.path.join(CASES_DIR, run_id + ".json"), "w",
                  encoding="utf-8") as f:
            json.dump(case, f, ensure_ascii=False, indent=2)
        print(f"[replay] 已写入 selftest 用例: pipeline/selftest_cases/{run_id}.json")
    return 0 if summary["FAIL"] else 1


def main():
    ap = argparse.ArgumentParser(description="失败现场快照与回放")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--replay", metavar="RUN_ID")
    ap.add_argument("--promote", action="store_true",
                    help="回放后把该事故写入 selftest 用例")
    args = ap.parse_args()
    if args.list:
        cases = list_cases()
        if not cases:
            print("[snapshot] 暂无失败快照")
        for c in cases:
            print(f"  {c['run_id']}  {c['stage']}  exit={c['exit_code']}  "
                  f"{c['title']}")
        return 0
    if args.replay:
        return replay(args.replay, args.promote)
    ap.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
