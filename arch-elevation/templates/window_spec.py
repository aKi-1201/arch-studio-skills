# -*- coding: utf-8 -*-
"""（專案名稱）開窗設計 → windows.json。執行：python -B -X utf8 window_spec.py
每一條註明來源：使用者標註的圖檔與日期。種類先定（高、窗台、分割），再逐面放；同一種窗只有一份尺寸。範例對應 build_model.py 的三層房子。
"""
import json
import os

from winkit import Windows

HERE = os.path.dirname(os.path.abspath(__file__))
CFG = json.load(open(os.path.join(HERE, "project.json"), encoding="utf-8"))
W = Windows(dict((k, v) for k, v in CFG["levels"].items() if not k.startswith("_")))

W.type("雙開窗", h=1.40, sill=0.90, nv=2)
W.type("單開窗", h=1.40, sill=0.90)
W.type("落地窗", h=2.40, sill=0.0, nv=3)

W.put("S", "落地窗", 0.30, 5.70, ["1F"], h=3.40, nv=4, hs=[2.40])        # 大廳：貼柱、梁底，橫框＝門頂
W.put("S", "落地窗", 6.30, 11.70, ["1F"], h=3.40, nv=4, hs=[2.40])
W.put("S", "落地窗", 0.30, 5.70, ["2F"], nv=4)                            # 出陽台
W.put("S", "雙開窗", 7.20, 8.80, ["2F"])
W.put("S", "雙開窗", 9.20, 10.80, ["2F"])
W.put("S", "落地窗", 6.30, 11.70, ["3F"], h=2.60, nv=4, hs=[0.90])        # 外凸量體
W.put("S", "雙開窗", 2.20, 3.80, ["3F"])
W.put("W", "雙開窗", 1.20, 2.80, ["2F", "3F"])
W.mirror("W", 4.5)
W.put("E", "單開窗", 1.50, 2.30, ["1F", "2F", "3F"])
W.put("N", "雙開窗", 1.50, 3.10, ["1F", "2F", "3F"])

W.save(os.path.join(HERE, "windows.json"))
