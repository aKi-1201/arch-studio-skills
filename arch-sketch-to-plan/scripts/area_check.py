# -*- coding: utf-8 -*-
"""面積對照：配置圖（cadkit 的 rooms.json）vs 需求（定性定量表）。

    python area_check.py rooms.json program.csv [--out area_table.md]
program 可以是 .csv 或 .xlsx（第一個工作表），要有「空間名稱」與「面積」兩欄（欄名含 name/名稱、area/面積 即可）。
rooms.json 每筆的 "program" 對應需求表的空間名稱（同一需求可由多個空間加總）。
只做對照，不判斷「超過可以嗎」—— 例如有的老師說面積是下限、超過沒關係，這要問使用者。
"""
import argparse
import csv
import json
import os
from collections import defaultdict


def load_program(path):
    rows = []
    if path.lower().endswith((".xlsx", ".xlsm")):
        import openpyxl
        ws = openpyxl.load_workbook(path, data_only=True).worksheets[0]
        data = [[c if c is not None else "" for c in r] for r in ws.iter_rows(values_only=True)]
    else:
        with open(path, encoding="utf-8-sig") as f:
            data = list(csv.reader(f))
    hdr_i = next(i for i, r in enumerate(data) if any(("名稱" in str(c) or "name" in str(c).lower()) for c in r))
    hdr = [str(c) for c in data[hdr_i]]
    ni = next(i for i, c in enumerate(hdr) if "名稱" in c or "name" in c.lower())
    ai = next(i for i, c in enumerate(hdr) if "面積" in c or "area" in c.lower())
    for r in data[hdr_i + 1:]:
        if len(r) > max(ni, ai) and str(r[ni]).strip():
            try:
                rows.append((str(r[ni]).strip(), float(str(r[ai]).replace("m²", "").replace("m2", "").strip())))
            except ValueError:
                pass
    return rows


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("rooms"); ap.add_argument("program"); ap.add_argument("--out")
    a = ap.parse_args()
    rooms = json.load(open(a.rooms, encoding="utf-8"))
    got = defaultdict(float); members = defaultdict(list)
    for r in rooms:
        got[r["program"]] += r["area"]; members[r["program"]].append("%s %s %.1f" % (r.get("floor", ""), r["name"], r["area"]))
    prog = load_program(a.program)
    lines = ["| 需求空間 | 需求 m² | 設計 m² | 差 | 由哪些空間組成 |", "|---|---:|---:|---:|---|"]
    seen = set()
    for name, need in prog:
        g = got.get(name, 0.0); seen.add(name)
        lines.append("| %s | %.1f | %.1f | %+.1f | %s |" % (name, need, g, g - need, "；".join(members.get(name, [])) or "（未配置）"))
    extra = [k for k in got if k not in seen]
    for k in extra:
        lines.append("| %s（需求表沒有） | — | %.1f | — | %s |" % (k, got[k], "；".join(members[k])))
    total = sum(r["area"] for r in rooms)
    lines.append("| **合計** | %.1f | %.1f | %+.1f | |" % (sum(n for _, n in prog), total, total - sum(n for _, n in prog)))
    md = "\n".join(lines)
    print(md)
    if a.out:
        open(a.out, "w", encoding="utf-8").write(md + "\n")


if __name__ == "__main__":
    main()
