# -*- coding: utf-8 -*-
"""比對兩份 DXF（找出使用者在 AutoCAD 改了什麼）：python diff_dxf.py old.dxf new.dxf [--unit 1000] [--frame project.json]

依「圖層＋類型＋幾何（取到 1 cm）」比對，列出只在舊檔／只在新檔的圖元。
- 文字比對對齊點（align_point）而不是插入點：AutoCAD 存檔時會重算對齊文字的插入點，比插入點會誤判成「移動」。
- 給 --frame 時座標用局部座標（m）顯示，比較好對照設計值。
- AutoCAD 改存後只是精度不同（差 < 1 cm）的圖元不會列出。
"""
import argparse
import json
import sys
from collections import Counter
import ezdxf
from ezdxf import path as zp


def signatures(path, to_loc, unit):
    out = Counter()
    for e in ezdxf.readfile(path).modelspace():
        t = e.dxftype(); L = e.dxf.layer
        try:
            if t in ("TEXT", "MTEXT"):
                al = t == "TEXT" and (e.dxf.get("halign", 0) or e.dxf.get("valign", 0)) and e.dxf.hasattr("align_point")
                p = to_loc(e.dxf.align_point if al else e.dxf.insert)
                s = e.dxf.text if t == "TEXT" else e.plain_text()
                out[(L, t, s, round(p[0], 2), round(p[1], 2))] += 1
            elif t == "INSERT":
                p = to_loc(e.dxf.insert)
                out[(L, t, e.dxf.name, round(p[0], 2), round(p[1], 2), round(e.dxf.rotation, 1))] += 1
            else:
                pts = [to_loc(q) for q in zp.make_path(e).flattening(0.01 * unit)]
                pts = [(round(x, 2), round(y, 2)) for x, y in pts]
                if pts[::-1] < pts: pts = pts[::-1]
                out[(L, t, tuple(pts))] += 1
        except Exception:
            out[(L, t, "?")] += 1
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("old"); ap.add_argument("new"); ap.add_argument("--unit", type=float, default=1000.0)
    ap.add_argument("--frame"); ap.add_argument("--max", type=int, default=60)
    a = ap.parse_args()
    if a.frame:
        sys.path.insert(0, __import__("os").path.dirname(__file__))
        from frame import load_frame
        f = load_frame(a.frame); to_loc = lambda p: f.to_local(p); unit = f.unit
    else:
        unit = a.unit; to_loc = lambda p: (p[0] / unit, p[1] / unit)
    A, B = signatures(a.old, to_loc, unit), signatures(a.new, to_loc, unit)
    gone, new = A - B, B - A
    by_layer = Counter(); [by_layer.update({("-", k[0]): n}) for k, n in gone.items()]; [by_layer.update({("+", k[0]): n}) for k, n in new.items()]
    print("舊檔獨有 %d、新檔獨有 %d（座標單位：%s）" % (sum(gone.values()), sum(new.values()), "局部 m" if a.frame else "m"))
    print("依圖層：" + "，".join("%s%s×%d" % (s, L, n) for (s, L), n in sorted(by_layer.items(), key=lambda x: x[0][1])))
    for tag, C in (("－ 舊檔有、新檔沒有", gone), ("＋ 新檔才有", new)):
        print(tag)
        for k, n in sorted(C.items(), key=str)[:a.max]:
            print("   %s %s %s" % (n, k[:2], str(k[2:])[:150]))


if __name__ == "__main__":
    main()
