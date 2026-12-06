# -*- coding: utf-8 -*-
"""工作台流程编排器 —— 包装 pipeline/run_all.py 的十个阶段。

设计要点:
  1. 实时进度: 每阶段开始/结束/每行关键输出都推事件给 SSE 前端
  2. 阶段汇报: 每阶段产出 output_summary( stdout 摘要 ) + artifacts(新文件)
  3. 检查点: 在 ② / ④ / ⑦ / ⑨ 之前暂停, 用户可 确认 / 修改 / 补充反馈
  4. 修改生效: 写回 brief.json -> spec.py 重编译 -> data/spec.json 更新;
     受影响阶段(spec hash 改变)自动重跑, 保证后续流程用新规格
  5. 不改原有流水线: 仍然逐个调用原 pipeline 脚本, 无工作台时 run_all.py 照常可用
"""
from __future__ import print_function

import hashlib
import json
import os
import queue
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PIPE = os.path.join(ROOT, "pipeline")
sys.path.insert(0, PIPE)

import config
import spec as spec_mod

PY = sys.executable

STAGES = [
    ("① 公开数据获取", "fetch_public_data.py"),
    ("② 要素构建", "build_features.py"),
    ("③ GB12319 渲染", "render_chart.py"),
    ("④ 质检", "qa_check.py"),
    ("⑤ GeoJSON 导出", "export_geojson.py"),
    ("⑥ ArcGIS 数据包", "arcgis_bridge.py"),
    ("⑦ ArcGIS 智能制图", "arcgis_render.py"),
    ("⑧ 动态海图", "make_webmap.py"),
    ("⑨ 终检", "qa_check.py"),
    ("⑩ 回归门自测", "selftest.py"),
]
OPTIONAL = {"arcgis_render.py"}

# 检查点: key 为阶段脚本名; done=阶段完成后暂停, before=阶段开始前暂停
CHECKPOINTS = {
    "build_features.py": ("要素模型已就绪",
                          "可修改图名/图号/安全水深/重点要素, 修改会写回任务书并影响后续阶段"),
    "qa_check.py#1": ("质检完成", "请复核 WARN 项; 可补充反馈或直接确认"),
    "make_webmap.py": ("出图前最后确认", "确认后进入终检与自测"),
}

FEEDBACK_PATH = os.path.join(ROOT, "workbench", "feedback.json")


def now():
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


class Workbench(object):
    def __init__(self):
        self.lock = threading.RLock()
        self.subscribers = set()
        self.state = {
            "status": "idle", "run_id": None, "stage_index": -1,
            "stage": "未开始", "progress": 0, "started_at": None,
            "logs": [], "stages": [], "checkpoint": None,
            "alerts": [], "spec": {}, "feedback": [],
        }
        self._pause = threading.Event()
        self._stop = threading.Event()
        self._thread = None
        self._snapshot = {}

    # ------------------------------------------------------------ SSE
    def subscribe(self):
        q = queue.Queue(maxsize=200)
        with self.lock:
            self.subscribers.add(q)
        return q

    def unsubscribe(self, q):
        with self.lock:
            self.subscribers.discard(q)

    def publish(self, event="state"):
        payload = json.dumps({"event": event, "state": self.snapshot()},
                             ensure_ascii=False)
        with self.lock:
            dead = []
            for q in self.subscribers:
                try:
                    q.put_nowait(payload)
                except queue.Full:
                    dead.append(q)
            for q in dead:
                self.subscribers.discard(q)

    def snapshot(self):
        with self.lock:
            return json.loads(json.dumps(self.state, ensure_ascii=False))

    def log(self, text, level="info", stage=None):
        with self.lock:
            self.state["logs"].append({"at": now(), "level": level,
                                       "stage": stage or self.state["stage"],
                                       "text": text.rstrip()})
            if len(self.state["logs"]) > 400:
                self.state["logs"] = self.state["logs"][-400:]
            if level in ("error", "warn"):
                self.state["alerts"].append({"at": now(), "level": level,
                                             "text": text.rstrip()})
        self.publish("log")

    # ------------------------------------------------------------ 控制
    def start(self, incremental=False):
        if self._thread and self._thread.is_alive():
            return False, "流程已在运行"
        self._stop.clear()
        self._pause.clear()
        with self.lock:
            self.state.update({"status": "running",
                               "run_id": datetime.now().strftime("%Y%m%d-%H%M%S"),
                               "stage_index": -1, "stage": "准备中",
                               "progress": 0, "started_at": now(),
                               "logs": [], "stages": [], "checkpoint": None,
                               "alerts": [], "spec": spec_mod.load(),
                               "feedback": self._load_feedback()})
        self._thread = threading.Thread(target=self._run,
                                        args=(incremental,), daemon=True)
        self._thread.start()
        self.publish()
        return True, "已启动"

    def stop(self):
        self._stop.set()
        self._pause.set()          # 放行检查点等待
        self.log("收到停止请求", "warn")
        return True

    def decide(self, action, changes=None, feedback=None):
        cp = self.state.get("checkpoint")
        if not cp:
            return False, "当前没有待确认的检查点"
        changes = changes or {}
        applied = []
        if action in ("modify", "confirm") and changes:
            applied = self._apply_changes(changes)
        if feedback:
            with self.lock:
                self.state["feedback"].append({"at": now(), "stage": cp["stage"],
                                               "text": feedback})
            self._save_feedback()
        with self.lock:
            self.state["checkpoint"] = None
            self.state["status"] = "running"
            self.state["last_decision"] = {"action": action,
                                           "changes": changes,
                                           "feedback": feedback}
            if applied:
                self.state["spec"] = spec_mod.load()
        cp["decision"] = {"action": action, "changes": changes,
                          "feedback": feedback, "applied": applied,
                          "at": now()}
        self.log(f"检查点已确认: {action}" +
                 ("; 已修改 " + ", ".join(applied) if applied else ""),
                 "info", cp["stage"])
        self._pause.set()
        self.publish()
        return True, applied

    # ------------------------------------------------------------ 规格修改
    def _apply_changes(self, changes):
        brief = spec_mod.load_brief() or {}
        allowed = ("title", "chart_no", "chart_type", "safety_depth_m",
                   "draft_m", "requirements", "place", "scale_denom",
                   "include_demo_features")
        applied = []
        for k in allowed:
            if k in changes and changes[k] not in (None, ""):
                brief[k] = changes[k]
                applied.append(k)
        if not applied:
            return []
        p = os.path.join(config.DATA_DIR, "brief.json")
        with open(p, "w", encoding="utf-8") as f:
            json.dump(brief, f, ensure_ascii=False, indent=2)
        s = spec_mod.load(force=True)
        self.log("规格已重编译: " + s["chart_no"] + " / " + s["title"], "info")
        # 让 stage_cache 感知规格变化
        try:
            import stage_cache
            stage_cache.clear()
        except Exception as e:                       # noqa: BLE001
            self.log("阶段缓存清理失败: " + str(e), "warn")
        return applied

    def _load_feedback(self):
        if os.path.exists(FEEDBACK_PATH):
            try:
                with open(FEEDBACK_PATH, encoding="utf-8") as f:
                    return json.load(f)
            except Exception:                        # noqa: BLE001
                pass
        return []

    def _save_feedback(self):
        with self.lock:
            data = list(self.state["feedback"])
        with open(FEEDBACK_PATH, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

    # ------------------------------------------------------------ 主循环
    def _run(self, incremental):
        spec_before = spec_mod.load().get("spec_hash")
        results = []
        i = 0
        while i < len(STAGES):
            name, script = STAGES[i]
            if self._stop.is_set():
                break
            cp_key = script + ("#1" if script == "qa_check.py" and i > 3 else "")
            # 阶段前检查点(出图前确认)
            if cp_key == "make_webmap.py":
                self._checkpoint("make_webmap.py", "出图前最后确认",
                                 "确认后进入终检与自测; 可补充反馈",
                                 results[-2:])
            spec_hash = spec_mod.load().get("spec_hash")
            with self.lock:
                self.state.update({"stage": name, "stage_index": i,
                                   "progress": int(100 * i / len(STAGES)),
                                   "status": "running"})
                rec = {"name": name, "script": script, "status": "running",
                       "started_at": now(), "lines": [], "artifacts": [],
                       "spec_hash": spec_hash}
                self.state["stages"].append(rec)
            self.publish()
            self.log("开始 " + name, "info", name)

            skip_stage = False
            if incremental:
                try:
                    import stage_cache
                    skip_stage, why = stage_cache.should_skip(name)
                    if skip_stage:
                        self.log("跳过 " + name + ": " + why, "info", name)
                except Exception as e:               # noqa: BLE001
                    self.log("增量检查失败: " + str(e), "warn", name)

            before = self._files_snapshot()
            t0 = time.time()
            cmd = [PY, os.path.join(PIPE, script)]
            if script == "qa_check.py" and i == 8:
                cmd.append("--strict")
            # 增量判断在工作台侧完成, 不向子脚本传 --incremental
            # (子脚本中只有 run_all.py 认识该参数)
            env = dict(os.environ)
            env["PYTHONUNBUFFERED"] = "1"
            rc = 0
            try:
                if skip_stage:
                    self.log(name + " [增量跳过]", "info", name)
                else:
                    p = subprocess.Popen(cmd, cwd=ROOT, env=env,
                                         stdout=subprocess.PIPE,
                                         stderr=subprocess.STDOUT,
                                         text=True, encoding="utf-8",
                                         errors="replace", bufsize=1)
                    for line in p.stdout:
                        if self._stop.is_set():
                            p.terminate()
                            break
                        line = line.rstrip()
                        with self.lock:
                            rec["lines"].append(line)
                            if len(rec["lines"]) > 120:
                                rec["lines"] = rec["lines"][-120:]
                        if any(k in line for k in ("[QA]", "[build]", "[webmap]",
                                                   "[preflight]", "saved:", "ERROR",
                                                   "Traceback", "警告", "WARN", "FAIL")):
                            self.log(line, "error" if ("ERROR" in line or
                                     "Traceback" in line or "FAIL" in line)
                                     else "info", name)
                        self.publish("log")
                    rc = p.wait()
            except Exception as e:                   # noqa: BLE001
                rc, line = 1, f"启动失败: {e}"
                self.log(line, "error", name)
                with self.lock:
                    rec["lines"].append(line)

            new_files = [f for f in self._files_snapshot()
                         if f not in before]
            with self.lock:
                rec["status"] = ("skipped" if rc == 0 and not new_files else
                                 "ok" if rc == 0 else
                                 "skipped" if rc == 2 and script in OPTIONAL else
                                 "failed")
                rec["ended_at"] = now()
                rec["duration_s"] = round(time.time() - t0, 1)
                rec["returncode"] = rc
                rec["artifacts"] = new_files[:20]
                rec["summary"] = self._summarize(rec)
                self.state["progress"] = int(100 * (i + 1) / len(STAGES))
            results.append(rec)
            self.publish()
            self.log(f"完成 {name} ({rc}, {rec['duration_s']}s)", "info", name)

            if rc != 0 and not (rc == 2 and script in OPTIONAL):
                with self.lock:
                    self.state["status"] = "failed"
                self._checkpoint(script, f"阶段失败: {name}",
                                 "可修改任务书后重试, 或补充反馈后继续", results[-2:])
                self._wait_checkpoint()
                if self._stop.is_set():
                    break
                if (self.state.get("last_decision") or {}).get("action") == "retry":
                    i -= 1          # 重跑当前阶段(循环末尾 i+=1)
                    with self.lock:
                        self.state["stages"] = self.state["stages"][:-1]
                    self.publish()
                else:
                    break

            if cp_key in CHECKPOINTS:
                title, desc = CHECKPOINTS[cp_key]
                self._checkpoint(cp_key, title, desc, results[-3:])
                self._wait_checkpoint()
                if self._stop.is_set():
                    break
            if incremental:
                try:
                    import stage_cache
                    stage_cache.mark(name, ok=rc == 0)
                except Exception:                    # noqa: BLE001
                    pass
            if spec_mod.load().get("spec_hash") != spec_before:
                self.log("规格在检查点被修改, 后续阶段将使用新规格", "info")
            i += 1

        with self.lock:
            self.state["status"] = "stopped" if self._stop.is_set() else \
                "failed" if any(r["status"] == "failed" for r in results) else "done"
            self.state["stage"] = "完成" if self.state["status"] == "done" else \
                self.state["stage"]
            self.state["progress"] = 100 if self.state["status"] == "done" else \
                self.state["progress"]
        self.publish()

    def _checkpoint(self, key, title, desc, recent):
        s = spec_mod.load()
        with self.lock:
            self.state["checkpoint"] = {
                "id": key, "stage": self.state["stage"], "title": title,
                "desc": desc, "at": now(),
                "fields": {
                    "title": s["title"], "chart_no": s["chart_no"],
                    "chart_type": s["chart_type"],
                    "safety_depth_m": s["safety_depth_m"],
                    "draft_m": s["draft_m"],
                    "requirements": s.get("requirements", ""),
                },
                "recent": [{"name": r["name"], "summary": r["summary"],
                            "artifacts": r["artifacts"]} for r in recent],
            }
            self.state["status"] = "paused"
        self._pause.clear()
        self.publish("checkpoint")
        self.log("检查点: " + title, "warn")

    def _wait_checkpoint(self):
        while not self._pause.is_set() and not self._stop.is_set():
            self._pause.wait(0.3)
        if self._stop.is_set():
            with self.lock:
                self.state["checkpoint"] = None
                self.state["status"] = "stopped"

    @staticmethod
    def _files_snapshot():
        out = set()
        for base in (config.OUTPUT_DIR, config.DATA_DIR):
            for root, _dirs, files in os.walk(base):
                for f in files:
                    p = os.path.join(root, f)
                    try:
                        out.add((p, os.path.getmtime(p), os.path.getsize(p)))
                    except OSError:
                        pass
        return out

    @staticmethod
    def _summarize(rec):
        keys = ("[QA]", "[build]", "[webmap]", "[preflight]", "[export]",
                "[arcgis]", "saved:", "环", "要素", "水深点", "FAIL", "WARN")
        lines = [l for l in rec["lines"] if any(k in l for k in keys)]
        pending = []
        for l in rec["lines"]:
            if "WARN" in l or "FAIL" in l:
                pending.append(l.strip())
        return {"key_lines": lines[-8:], "output_lines": len(rec["lines"]),
                "pending": pending[:5],
                "artifacts": [os.path.relpath(p[0], ROOT) for p in rec["artifacts"]]}


wb = Workbench()
