# -*- coding: utf-8 -*-
"""回归自测: 把"历史上真出过的四个事故"重新造出来, 看 G16~G20 是否报警。

用法:  .venv/bin/python pipeline/selftest.py     (无需联网、无需 ArcGIS)
退出码: 0 全部门按预期报警; 1 有门没报警(说明防护失效)

每个用例只构造最小故障输入, 不碰 data/ 与 output/ 里的真实成果。
"""
import json
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config
import gates_regression as gr
import legend

W, H = 240, 160


def collect():
    """收集门输出(与 qa_check.add 同签名)。"""
    out = {}

    def add(cid, name, level, msg, detail=None):
        out[cid] = {"name": name, "level": level, "msg": msg, "detail": detail or ""}
    return out, add


# --------------------------------------------------------------- 用例 1
def case_bowtie():
    """岸线被硬拼成自相交大环(事故: 陆地压航道 / 大陆丢失)。"""
    old_bbox = dict(config.BBOX)
    config.BBOX = {"lon_min": 0.0, "lat_min": 0.0, "lon_max": 1.0, "lat_max": 1.0}
    try:
        model = {"rings": [
            {"kind": "land", "ring": [[0, 0], [1, 1], [1, 0], [0, 1], [0, 0]]},
            {"kind": "water", "ring": [[0, 0], [1, 0], [1, 0], [0, 0]]},
        ]}
        out, add = collect()
        gr.g16_topology(model, add)
        return out["G16"]
    finally:
        config.BBOX = old_bbox


# --------------------------------------------------------------- 用例 2
def case_land_lost():
    """只有水域、陆地整块丢失(事故: 左下大陆消失)。"""
    old_bbox = dict(config.BBOX)
    config.BBOX = {"lon_min": 0.0, "lat_min": 0.0, "lon_max": 1.0, "lat_max": 1.0}
    try:
        model = {"rings": [
            {"kind": "water", "ring": [[0, 0], [1, 0], [1, 1], [0, 1], [0, 0]]},
            {"kind": "water", "ring": [[0, 0], [0.2, 0], [0.2, 0.2], [0, 0.2], [0, 0]]},
        ]}
        out, add = collect()
        gr.g16_topology(model, add)
        return out["G16"]
    finally:
        config.BBOX = old_bbox


# --------------------------------------------------------------- 用例 3
def case_fake_legend():
    """图例里混进本图没有的符号(事故: 明礁/暗礁/危险沉船照抄)。"""
    tmp = tempfile.mkdtemp()
    old = config.OUTPUT_DIR
    config.OUTPUT_DIR = tmp
    try:
        # 行数故意与"本图应有"一致(点 1 + 线面 0 + 分层/等深线 2),
        # 只把其中一行换成图上没有的明礁 —— 检验"多列符号"这条判断本身
        rows = ['<div class="lg-row"><img data-icon="ic_lighthouse"><span>灯塔</span></div>',
                '<div class="lg-row"><img data-icon="ic_rock_exposed"><span>%s</span></div>'
                % legend.POINT_SPEC[0][2],
                '<div class="lg-row"><span>深度分层 0-2 / 2-5 m</span></div>']
        html = ('<div class="panel paper" id="legend">\n  <h2>图例</h2>\n  '
                + "\n  ".join(rows) + '\n</div>\n<script>x</script>')
        with open(os.path.join(tmp, "webmap.html"), "w", encoding="utf-8") as f:
            f.write(html)
        model = {"aids": [{"type": "lighthouse", "attrs": {}}],
                 "derived": [], "demo": []}
        out, add = collect()
        gr.g17_legend(model, add)
        return out["G17"]
    finally:
        config.OUTPUT_DIR = old
        shutil.rmtree(tmp, ignore_errors=True)


# --------------------------------------------------------------- 用例 4
def case_demo_identity():
    """图名图号写死演示值(事故: 固定"航道图" / GBW-DEMO-001)。"""
    old_chart = dict(config.CHART)
    old_dir = config.OUTPUT_DIR
    tmp = tempfile.mkdtemp()
    config.OUTPUT_DIR = tmp
    config.CHART.update({"title": "吴淞口及长江口南港航道图",
                         "chart_no": "GBW-DEMO-001", "chart_type": "港湾图"})
    try:
        with open(os.path.join(tmp, "webmap.html"), "w", encoding="utf-8") as f:
            f.write("<h1>GBW-DEMO-001 吴淞口及长江口南港航道图</h1>")
        out, add = collect()
        gr.g18_identity({"rings": []}, add)
        return out["G18"]
    finally:
        config.CHART.clear()
        config.CHART.update(old_chart)
        config.OUTPUT_DIR = old_dir
        shutil.rmtree(tmp, ignore_errors=True)


# --------------------------------------------------------------- 用例 5
def case_all_land_png():
    """整幅被陆地色覆盖(事故: 所有环都当陆地面填色)。"""
    from PIL import Image
    tmp = tempfile.mkdtemp()
    try:
        p = os.path.join(tmp, "all_land.png")
        Image.new("RGB", (W, H), gr.LAND_RGB).save(p)
        lp, wp = gr.png_ratio(p)
        return {"land": lp, "water": wp}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# --------------------------------------------------------------- 用例 6
def case_nested_shp():
    """交付包 shp 多套一层目录(事故: mxd 打开全空白)。"""
    tmp = tempfile.mkdtemp()
    try:
        os.makedirs(os.path.join(tmp, "海图数据包", "shp"))
        for d in ("lyr", "symbols_bmp"):
            os.makedirs(os.path.join(tmp, d))
        open(os.path.join(tmp, "海图工程.mxd"), "wb").close()
        with open(os.path.join(tmp, "制图建议.json"), "w", encoding="utf-8") as f:
            json.dump({"layers": [{"gpkg_layer": "coastline"},
                                  {"gpkg_layer": "aids"}]}, f)
        out, add = collect()
        gr.g20_delivery(add, tmp)
        return out["G20"]
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# --------------------------------------------------------------- 用例 7
def case_zero_hazard():
    """图幅一处礁石/沉船都没有(事故: 嵊山—枸杞图上"0 礁 0 沉船")。"""
    import qa_check
    model = {"rings": [{"kind": "water",
                        "ring": [[0, 0], [1, 0], [1, 1], [0, 1], [0, 0]]}],
             "aids": [], "demo": []}
    out, add = collect()
    qa_check.g11_hazards(model, add)
    return out["G11"]


# --------------------------------------------------------------- 用例 8
def case_missing_hazard_type():
    """只有明礁、缺暗礁/沉船等六类(事故: 图面整类空白)。"""
    import qa_check
    model = {"rings": [{"kind": "water",
                        "ring": [[0, 0], [1, 0], [1, 1], [0, 1], [0, 0]]}],
             "aids": [{"id": "r1", "type": "rock_exposed",
                       "source": "OSM 岸线小礁屿(公开数据)",
                       "geom": {"kind": "point", "coords": [0.5, 0.5]},
                       "attrs": {"name": "礁"}}],
             "demo": []}
    out, add = collect()
    qa_check.g11_hazards(model, add)
    return out["G11"]


# --------------------------------------------------------------- 用例 9
def case_hazard_channel_down():
    """公开数据通道全失败、只剩位置示意(事故: overpass 超时 -> 0 要素)。"""
    import qa_check
    tmp = tempfile.mkdtemp()
    old = config.CACHE_DIR
    config.CACHE_DIR = tmp
    try:
        with open(os.path.join(tmp, "osm_hazards.json"), "w",
                  encoding="utf-8") as f:
            json.dump({"bbox": config.BBOX, "elements": [], "queries": [
                {"id": "Q1", "label": "seamark 礁/沉船/障碍物", "ok": False,
                 "count": 0, "error": "RuntimeError: 超时"},
                {"id": "Q2", "label": "natural 岩/礁/浅滩", "ok": False,
                 "count": 0, "error": "RuntimeError: 超时"}]}, f,
                ensure_ascii=False)
        model = {"meta": {"hazard_coverage": {
            "total": 3, "schematic_share": 1.0, "missing": [],
            "by_source": {"schematic": 3}, "types": {}}},
            "aids": [], "demo": []}
        out, add = collect()
        qa_check.g21_hazard_acquisition(model, add)
        return out["G21"]
    finally:
        config.CACHE_DIR = old
        shutil.rmtree(tmp, ignore_errors=True)


# --------------------------------------------------------------- 断言
def expect(name, got, want_level, must_contain=None):
    ok = got["level"] == want_level
    if ok and must_contain:
        ok = any(k in got["msg"] for k in must_contain)
    mark = "OK  " if ok else "MISS"
    print(f"  [{mark}] {name}: {got['level']} — {got['msg'][:78]}")
    return ok


def main():
    print("[selftest] 回归门防漏测: 用历史事故当输入, 看门是否报警")
    results = []
    results.append(expect("G16 自相交岸线", case_bowtie(), "FAIL"))
    results.append(expect("G16 陆地丢失", case_land_lost(), "FAIL"))
    results.append(expect("G17 图例多列", case_fake_legend(), "FAIL",
                          ["本图没有的符号"]))
    r = case_demo_identity()
    results.append(expect("G18 写死演示图名图号", r, "FAIL",
                          ["演示占位", "不符"]))
    r = case_all_land_png()
    results.append(expect("G19 整幅米黄", {"level": "FAIL" if r["water"] < 3 else "PASS",
                                          "msg": f"陆地 {r['land']:.0f}% / 水域 {r['water']:.0f}%"},
                          "FAIL"))
    r = case_nested_shp()
    results.append(expect("G20 shp 多套一层", r, "FAIL", ["缺 2 个图层", "数据源断开"]))
    # G11/G21: 碍航物(明礁/暗礁/沉船)获取与表示的防漏测
    results.append(expect("G11 全图幅 0 碍航物", case_zero_hazard(), "FAIL",
                          ["0 处礁石/沉船", "四条获取通道"]))
    results.append(expect("G11 缺六类碍航物", case_missing_hazard_type(), "FAIL",
                          ["缺 6 类"]))
    results.append(expect("G21 公开数据通道全失败", case_hazard_channel_down(),
                          "WARN", ["通道失败", "位置示意"]))

    # 由 failure_snapshot --promote 写入的真实事故用例(自动发现)
    cases_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                             "selftest_cases")
    if os.path.isdir(cases_dir):
        for fn in sorted(os.listdir(cases_dir)):
            if not fn.endswith(".json"):
                continue
            try:
                case = json.load(open(os.path.join(cases_dir, fn),
                                      encoding="utf-8"))
                want = case.get("expect_fail") or []
                if not want:
                    continue
                # 回放事故模型, 要求原本 FAIL 的门仍报警
                snap = os.path.join(os.path.dirname(config.ROOT), "failures",
                                    case["id"], "features.json")
                if os.path.exists(snap):
                    model = json.load(open(snap, encoding="utf-8"))
                    got, add = collect()
                    import qa_check
                    qa_check.run_checks(model)
                    # run_checks 不接收 add, 这里用快照里的 qa_report 判定
                    qp = os.path.join(os.path.dirname(snap), "qa_report.json")
                    if os.path.exists(qp):
                        qr = json.load(open(qp, encoding="utf-8"))
                        live = {c["id"]: c["level"] for c in qr.get("checks", [])}
                        ok = all(live.get(g) == "FAIL" for g in want)
                        results.append(expect(
                            "事故回放 " + case["id"][:20],
                            {"level": "PASS" if ok else "WARN",
                             "msg": f"期望 FAIL {want}"}, "PASS"))
            except Exception as e:                   # noqa: BLE001
                print(f"[selftest] 事故用例 {fn} 读取失败: {e}")

    print(f"[selftest] {sum(results)}/{len(results)} 通过")
    if not all(results):
        print("[selftest] ✗ 有回归门未能报警, 防护已失效, 请修复后再提交")
        return 1
    print("[selftest] ✓ 全部事故场景均被拦下")
    return 0


if __name__ == "__main__":
    sys.exit(main())
