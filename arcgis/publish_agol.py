# -*- coding: utf-8 -*-
"""
ArcGIS Online / Enterprise 发布脚本 (ArcGIS REST API)
=====================================================
把智能制图工作流的成果发布为托管图层 + Web 地图, 实现云端联动。

【运行环境】任意 Python 3(装 requests 即可, 不需要 arcpy)
【运行方式】配置下方 CONFIG 后: python publish_agol.py

流程: 生成令牌 -> 上传 GeoJSON 成为托管要素图层 -> 创建 Web 地图(含底图/图层)
合规: 发布前请确认数据可公开(本工作流为公开数据+演示要素, 无涉密内容)。
"""
import json
import os
import time

import requests

# ============================================================ 配置区
CONFIG = {
    "portal": "https://www.arcgis.com",   # 或企业门户 https://你的门户/portal
    "username": "你的ArcGIS账号",
    "password": "你的密码",               # 建议改用 OAuth/API Key, 见文档 06
    "title": "岱山长涂港及附近水域(演示) GB12319",
    "tags": "海图,GB12319,水深,航标,演示",
    "geojson": r"..\output\chart_features.geojson",   # 相对本脚本
}
# ============================================================

HERE = os.path.dirname(os.path.abspath(__file__))
GEOJSON = CONFIG["geojson"] if os.path.isabs(CONFIG["geojson"]) \
    else os.path.join(HERE, CONFIG["geojson"])


def token(portal, user, pw):
    r = requests.post(f"{portal}/sharing/rest/generateToken", data={
        "username": user, "password": pw, "referer": portal,
        "f": "json", "expiration": 60}).json()
    if "token" not in r:
        raise RuntimeError(f"获取令牌失败: {r.get('error', r)}")
    return r["token"]


def add_item(portal, tok, user):
    props = {
        "title": CONFIG["title"], "type": "GeoJson",
        "tags": CONFIG["tags"],
        "text": "AI 海图制图工作流产出(演示用途, 不得用于航海)。"
                "数据: GEBCO 2020 / ©OpenStreetMap(ODbL) / OpenSeaMap; "
                "图式: GB 12319-2022。",
    }
    with open(GEOJSON, "rb") as f:
        r = requests.post(
            f"{portal}/sharing/rest/content/users/{user}/addItem",
            data={**props, "f": "json", "token": tok},
            files={"file": ("chart_features.geojson", f)}).json()
    if not r.get("success"):
        raise RuntimeError(f"上传失败: {r}")
    return r["id"]


def publish(portal, tok, user, item_id):
    r = requests.post(
        f"{portal}/sharing/rest/content/users/{user}/publish",
        data={"f": "json", "token": tok, "itemID": item_id,
              "publishParameters": json.dumps(
                  {"name": "海图要素", "hasStaticData": True}),
              "fileType": "geojson"}).json()
    if "services" not in r:
        raise RuntimeError(f"发布失败: {r}")
    return r["services"][0]["serviceurl"]


def create_webmap(portal, tok, user, service_url):
    wm = {
        "version": "2.0",
        "operationalLayers": [{
            "id": "chart-layer", "title": CONFIG["title"],
            "url": service_url, "layerType": "ArcGISFeatureLayer",
            "visibility": True, "opacity": 1}],
        "baseMap": {"baseMapLayers": [
            {"id": "world-bathymetry", "layerType": "ArcGISTiledElevationLayer",
             "url": "https://elevation3d.arcgis.com/arcgis/rest/services/"
                    "WorldElevation3D/Terrain3D/ImageServer"}],
            "title": "Ocean"},
        "spatialReference": {"wkid": 4326},
        "initialState": {"viewpoint": {
            "targetGeometry": {"spatialReference": {"wkid": 4326},
                               "xmin": 122.06, "ymin": 30.17,
                               "xmax": 122.24, "ymax": 30.27}}},
    }
    r = requests.post(
        f"{portal}/sharing/rest/content/users/{user}/addItem",
        data={"f": "json", "token": tok, "type": "Web Map",
              "title": CONFIG["title"] + " 网页地图",
              "text": json.dumps(wm)}).json()
    return r.get("id")


def main():
    print("[1/4] 生成令牌 ...")
    tok = token(CONFIG["portal"], CONFIG["username"], CONFIG["password"])
    user = CONFIG["username"]
    print("[2/4] 上传 GeoJSON ...")
    item = add_item(CONFIG["portal"], tok, user)
    print(f"  itemID = {item}")
    print("[3/4] 发布托管要素图层 ...")
    url = publish(CONFIG["portal"], tok, user, item)
    print(f"  service = {url}")
    print("[4/4] 创建 Web 地图 ...")
    wm = create_webmap(CONFIG["portal"], tok, user, url)
    print(f"  webmap itemID = {wm}")
    print("完成。请在 ArcGIS Online 内容页查看:", CONFIG["title"])


if __name__ == "__main__":
    main()
