# -*- coding: utf-8 -*-
"""出圖前檢查：python check_dxf.py <file.dxf> --scale 100 --unit 1000 [--final] [--poche]

- DXF 結構（audit）、引用了不存在的圖層
- 討論用標記：Z-PEND（待確認）、Z-PROP（建議方案）還剩幾個 —— --final（評圖圖面）時有就算不通過
- 字太小：紙上大寫字高 < 1.0 mm 的文字（render 會把 < 2.5 pt 的字略過，等於沒印出來）
- --poche：剖切塗黑溢出牆身（只對「牆線＋另外塗黑」的圖有意義，例如 Revit 匯出）
結束碼：0 = 通過，1 = 有問題（列在輸出）
"""
import argparse
import sys
import ezdxf


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dxf"); ap.add_argument("--scale", type=float, default=100); ap.add_argument("--unit", type=float, default=1000)
    ap.add_argument("--final", action="store_true"); ap.add_argument("--poche", action="store_true")
    ap.add_argument("--min-mm", type=float, default=1.0)
    a = ap.parse_args()
    doc = ezdxf.readfile(a.dxf)
    msp = doc.modelspace()
    problems, notes = [], []
    aud = doc.audit()
    if aud.errors:
        problems.append("DXF audit 錯誤 %d 個" % len(aud.errors))
    missing = sorted({e.dxf.layer for e in msp} - {l.dxf.name for l in doc.layers})
    if missing:
        problems.append("圖元用到不存在的圖層：%s（線型會變實線）" % ", ".join(missing))
    zp = [e for e in msp if e.dxf.layer == "Z-PEND"]; zr = [e for e in msp if e.dxf.layer == "Z-PROP"]
    if zp or zr:
        msg = "討論標記還在：待確認 %d 件圖元、建議方案 %d 件圖元" % (len(zp), len(zr))
        (problems if a.final else notes).append(msg)
    small = []
    for e in msp.query("TEXT MTEXT"):
        h = e.dxf.height if e.dxftype() == "TEXT" else e.dxf.char_height
        mm = h / a.unit * 1000.0 / a.scale
        if mm < a.min_mm:
            small.append((mm, e.dxf.text if e.dxftype() == "TEXT" else e.plain_text()[:30]))
    if small:
        problems.append("紙上字高 < %.1f mm 的文字 %d 個，例：%s" % (a.min_mm, len(small),
                        "；".join("%s（%.2f mm）" % (s, mm) for mm, s in sorted(small)[:5])))
    if a.poche:
        sys.path.insert(0, __import__("os").path.dirname(__file__))
        from poche_lines import spills
        sp = spills(doc, a.unit)
        if sp:
            problems.append("塗黑疑似外溢 %d 處（柱子的塗黑可能被誤列）：%s" % (len(sp), "；".join(
                "(%.0f, %.0f) %.3f m²" % (x, y, ar) for _, ar, x, y in sp[:8])))
    for n in notes:
        print("提醒：" + n)
    if problems:
        print("不通過：\n  - " + "\n  - ".join(problems)); sys.exit(1)
    print("通過（audit 0 錯誤、圖層齊全%s）" % ("、無討論標記" if a.final else ""))


if __name__ == "__main__":
    main()
