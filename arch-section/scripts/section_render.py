# -*- coding: utf-8 -*-
"""sect_<名稱>_geom.json → 實際比例 PDF ＋ 預覽 PNG（＋ Photoshop 圖層、檢查圖）
    python -B -X utf8 section_render.py A B [--nogrid] [--check] [--layers] [--dir 路徑]
比例、紙張讀 project.json section.scale / paper；放不下就報錯，不偷改比例。使用者在 PDF 上畫過標註、或正開著 → 另存「(更新)」。
--nogrid：沒有柱線的版本（簡報用；列印用有柱線的）。--check：把檢查清單的編號圈在圖上（只給自己看，不是交圖用）。
--layers：塗黑、線、家具、標註各一張 300 dpi 透明 PNG，同一個畫布大小。
"""
import json
import os
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Circle, PathPatch, Polygon as MPoly, Rectangle
from matplotlib.path import Path

PT = 72 / 25.4
PAPERS = {"A4": (210, 297), "A3": (420, 297), "A2": (594, 420), "A1": (841, 594)}
# 線寬 mm、顏色。原則：剖到的最黑最粗，越後面越細越淡；家具、欄杆只當尺度參考，比建築淡一級
LINE = {"S-CUT": (.35, "#000000"), "S-GLAZ": (.13, "#1a1a1a"), "S-NEAR": (.15, "#2e2e2e"), "S-MID": (.09, "#808080"), "S-FAR": (.06, "#a8a8a8"), "S-OPEN": (.09, "#707070"), "S-OPEN-F": (.06, "#a8a8a8"),
        "S-FURN": (.09, "#7d7d7d"), "S-FURN-D": (.05, "#a8a8a8"), "S-RAIL": (.09, "#5a5a5a"), "S-RAIL-D": (.04, "#a0a0a0"), "S-GRND": (.50, "#000000"), "S-EARTH": (.05, "#9a9a9a"),
        "S-LEVL": (.13, "#000000"), "S-DIMS": (.09, "#000000"), "S-COLG": (.10, "#808080"), "S-COLG-IDEN": (.18, "#333333")}
ORDER = ["S-FURN-D", "S-RAIL-D", "S-FAR", "S-OPEN-F", "S-MID", "S-OPEN", "S-FURN", "S-RAIL", "S-NEAR"]
POCHE = {"black": "#000000", "grey": "#c9c9c9"}                              # 1/50 以上的大比例可用灰底黑框，看得出構造


class Sheet:
    def __init__(self, folder, name, grid=True):
        rd = lambda n: json.load(open(os.path.join(folder, n), encoding="utf-8"))
        self.dir, self.name, self.grid, self.G, self.cfg = folder, name, grid, rd("sect_%s_geom.json" % name), rd("project.json")
        E = self.cfg.get("section", {})
        self.scale, self.paper = E.get("scale", 200), E.get("paper", "A3")
        k = E.get("line_scale", 1.0 if self.scale >= 150 else 1.2 if self.scale >= 75 else 1.4)
        self.line = {n: (v[0] * k, v[1]) for n, v in dict(LINE, **E.get("line_override", {})).items()}
        self.poche = POCHE.get(E.get("poche", "black"), E.get("poche"))
        self.PW, self.PH = PAPERS[self.paper]
        self.mm = 1000.0 / self.scale
        self.model = rd("model.json") if os.path.exists(os.path.join(folder, "model.json")) else None
        self.key_z, self.label = E.get("key_plan_z"), E.get("label", self.cfg.get("name", ""))
        self._fit()

    def _fit(self):
        G, us, vs = self.G, [], []
        for c in [c for ls in G["lines"].values() for c in ls] + G["ground"] + G["earth"] + [c for _, c in G["anno"]] + [r for p in G["cut"] for r in p]:
            us += [q[0] for q in c]; vs += [q[1] for q in c]
        for x, y, s, h, al, *_ in G["texts"]:
            w = len(s) * h * .6 / self.mm
            us += [x - (0 if al == "left" else w if al == "right" else w / 2), x + (w if al == "left" else 0 if al == "right" else w / 2)] if al != "vert" else [x - h / self.mm]
            vs += [y, y + h / self.mm]
        for g in G["grid"] if self.grid else []:
            us += [g["u"] - 3.4 / self.mm, g["u"] + 3.4 / self.mm]; vs += [g["v0"] - 6.8 / self.mm, g["v1"]]
        self.box = min(us), min(vs), max(us), max(vs)
        w, h = (self.box[2] - self.box[0]) * self.mm, (self.box[3] - self.box[1]) * self.mm
        x0, x1, y0, y1 = 14.0, self.PW - 14.0, 35.0, self.PH - 14.0
        if w > x1 - x0 or h > y1 - y0:
            need = next((p for p in ("A3", "A2", "A1") if w <= PAPERS[p][0] - 28 and h <= PAPERS[p][1] - 49), None)
            raise SystemExit("1/%d 放不下 %s：圖面 %.0f × %.0f mm。改用 %s，或跟使用者確認換比例" % (self.scale, self.paper, w, h, need or "兩張"))
        self.key = self.model is not None and w + 46 <= x1 - x0
        if self.key:
            x1 -= 46
        self.ox, self.oy = x0 + (x1 - x0 - w) / 2, y0 + (y1 - y0 - h) / 2
        print("[%s] 圖面 %.0f × %.0f mm，1/%d %s" % (self.name, w, h, self.scale, self.paper))

    def P(self, u, v):
        return self.ox + (u - self.box[0]) * self.mm, self.oy + (v - self.box[1]) * self.mm

    def ln(self, ax, c, layer, z=5, **kw):
        w, col = self.line[layer]
        xs, ys = zip(*[self.P(*q) for q in c])
        ax.plot(xs, ys, color=col, lw=w * PT, zorder=z, solid_capstyle="butt" if layer in ("S-DIMS", "S-LEVL", "S-EARTH", "S-GRND") else "projecting", solid_joinstyle="miter", **kw)

    def draw(self, parts=("line", "furn", "poche", "anno"), frame=True, check=False):
        G = self.G
        fig = plt.figure(figsize=(self.PW / 25.4, self.PH / 25.4))
        ax = fig.add_axes([0, 0, 1, 1]); ax.set_xlim(0, self.PW); ax.set_ylim(0, self.PH); ax.axis("off")
        if "anno" in parts:
            for c in G["earth"]:
                self.ln(ax, c, "S-EARTH", 1)
            for g in G["grid"] if self.grid else []:                         # 柱線壓在塗黑下面，不切過黑的地方
                self.ln(ax, [(g["u"], g["v0"]), (g["u"], g["v1"])], "S-COLG", 1.5, dashes=(26, 5, 5, 5))
                x, y = self.P(g["u"], g["v0"])
                ax.add_patch(Circle((x, y - 3.2), 3.2, fc="white", ec=self.line["S-COLG-IDEN"][1], lw=self.line["S-COLG-IDEN"][0] * PT, zorder=6))
                ax.text(x, y - 3.25, g["n"], fontsize=(2.9 if len(g["n"]) < 3 else 2.2) * PT, ha="center", va="center", fontweight="bold", zorder=7)
        for i, k in enumerate(ORDER):
            if ("furn" if k.startswith("S-FURN") else "line") in parts:
                for c in G["lines"].get(k, []):
                    self.ln(ax, c, k, 2 + i * .01)
        if "poche" in parts:
            for r in G["cut"]:
                v, k = [], []
                for q in r:
                    v += [self.P(*p) for p in q]; k += [Path.MOVETO] + [Path.LINETO] * (len(q) - 2) + [Path.CLOSEPOLY]
                ax.add_patch(PathPatch(Path(v, k), fc=self.poche, ec=self.line["S-CUT"][1], lw=self.line["S-CUT"][0] * PT, joinstyle="miter", zorder=4))
            for c in G["lines"].get("S-GLAZ", []):
                self.ln(ax, c, "S-GLAZ", 4.1)
            for c in G["ground"]:
                self.ln(ax, c, "S-GRND", 4.2)
        if "anno" in parts:
            for k, c in G["anno"]:
                self.ln(ax, c, k, 6)
            for x, y, t, h, al, bold, mask in G["texts"]:
                px, py = self.P(x, y)
                ax.text(px, py, t, fontsize=h * PT * .95, ha={"left": "left", "right": "right", "center": "center", "vert": "right"}[al], va="center" if al == "vert" else "bottom", rotation=90 if al == "vert" else 0,
                        fontweight="bold" if bold else "normal", zorder=7, **({"bbox": dict(fc="white", ec="none", pad=.5)} if mask or (self.grid and al == "center" and not bold and y < 0) else {}))
            if frame:
                self.strip(ax)
            if self.key:
                self.key_plan(ax)
        if check:
            for i in G["issues"]:
                x, y = self.P(i["u"], i["z"])
                ax.add_patch(Circle((x, y), 3, fc="none", ec="#e00000", lw=.3 * PT, zorder=20))
                ax.text(x + 2.4, y + 2.4, "%d" % i["n"], fontsize=2.4 * PT, color="#e00000", fontweight="bold", zorder=20)
        return fig

    def strip(self, ax):
        x0, x1 = 14.0, self.PW - 14.0
        ax.add_patch(Rectangle((5, 5), self.PW - 10, self.PH - 10, fc="none", ec="black", lw=.5 * PT, zorder=10))
        ax.plot([x0, x1], [31, 31], color="black", lw=.6 * PT)
        ax.text(x0, 20, self.G["title"], fontsize=6 * PT, fontweight="bold")
        ax.text(x0, 14, "SCALE 1/%d" % self.scale, fontsize=2.6 * PT)
        ax.text(x1, 14, self.label, fontsize=2.6 * PT, fontweight="bold", ha="right")
        bx = x0 + 78
        ms = [0, 1, 2, 5, 10] if self.scale >= 150 else [0, .5, 1, 2, 4]
        for i, (a, b) in enumerate(zip(ms, ms[1:])):
            ax.add_patch(Rectangle((bx + a * self.mm, 20.5), (b - a) * self.mm, 1.2, fc="black" if i % 2 == 0 else "white", ec="black", lw=.15 * PT))
        for m in ms:
            ax.text(bx + m * self.mm, 22.5, "%g%s" % (m, " m" if m == ms[-1] else ""), fontsize=1.9 * PT, ha="center")

    def key_plan(self, ax):
        """索引平面：剖到的那一層＋剖線（一點鏈線、兩端粗、箭頭朝看的方向、字母）；轉折處照畫"""
        M, z = self.model, self.key_z
        zs = sorted(set(f["z"] for f in M["floors"] if f["z"] > -0.01))
        z = (zs[len(zs) // 2 - 1 if len(zs) > 1 else 0] + 1.0) if z is None else z
        segs = [(w["a"], w["b"], w["t"]) for w in M["walls"] if w["zb"] <= z < w["zt"]] + [([c["c"][0] - c["w"] / 2, c["c"][1]], [c["c"][0] + c["w"] / 2, c["c"][1]], c["d"]) for c in M["columns"] if c["zb"] <= z < c["zt"]]
        if not segs:
            return
        xs, ys = [p[0] for s in segs for p in s[:2]], [p[1] for s in segs for p in s[:2]]
        k = 30.0 / max(max(xs) - min(xs), max(ys) - min(ys))
        cx, cy, ox, oy = (max(xs) + min(xs)) / 2, (max(ys) + min(ys)) / 2, self.PW - 14 - 22, self.PH - 14 - 24
        Q = lambda p: (ox + (p[0] - cx) * k, oy + (p[1] - cy) * k)
        for a, b, t in segs:
            ax.plot(*zip(Q(a), Q(b)), color="#333", lw=max(t * k, .15) * PT, solid_capstyle="butt")
        L, d = [list(p) for p in self.G["line"]], self.G["d"]
        v = (d[1], -d[0])                                                     # 圖上由左到右的方向
        s = lambda p: p[0] * v[0] + p[1] * v[1]
        if s(L[0]) > s(L[-1]):
            L.reverse()
        rim = [s((x, y)) for x in (min(xs), max(xs)) for y in (min(ys), max(ys))]
        for p, e in ((L[0], min(rim) - 3 / k), (L[-1], max(rim) + 3 / k)):      # 剖線兩端固定伸出平面外 3 mm
            q = e - s(p)
            p[0] += v[0] * q; p[1] += v[1] * q
        ax.plot(*zip(*[Q(p) for p in L]), color="black", lw=.13 * PT, dashes=(8, 2, 1.5, 2))
        for p in L[1:-1]:                                                     # 轉折處加粗短線
            q = Q(p); ax.plot([q[0] - v[0], q[0] + v[0]], [q[1] - v[1], q[1] + v[1]], color="black", lw=.35 * PT)
        for p, sg in ((L[0], 1), (L[-1], -1)):
            x, y = Q(p)
            ax.plot([x, x + sg * v[0] * 2.4], [y, y + sg * v[1] * 2.4], color="black", lw=.4 * PT, solid_capstyle="butt")
            ax.add_patch(MPoly([(x - v[0] * .9 + d[0] * .4, y - v[1] * .9 + d[1] * .4), (x + v[0] * .9 + d[0] * .4, y + v[1] * .9 + d[1] * .4), (x + d[0] * 2.6, y + d[1] * 2.6)], closed=True, fc="black", ec="none"))
            ax.text(x - sg * v[0] * 2.2, y - sg * v[1] * 2.2, self.name, fontsize=2.4 * PT, ha="center", va="center", fontweight="bold")
        ax.text(ox, oy - (max(ys) - min(ys)) / 2 * k - 11, "KEY PLAN", fontsize=1.9 * PT, fontweight="bold", ha="center")

    def save(self, layers=False, check=False):
        base = os.path.join(self.dir, "SECTION_%s-%s_S1-%d_%s%s" % (self.name, self.name, self.scale, self.paper, "" if self.grid else "_無柱線"))
        if check:
            f = self.draw(check=True)
            f.savefig(os.path.join(self.dir, "sect_%s_check.png" % self.name), dpi=200); plt.close(f)
            print("  檢查圖 sect_%s_check.png（%d 處）" % (self.name, len(self.G["issues"])))
            return
        fig, out = self.draw(), base + ".pdf"
        n = 1
        while os.path.exists(out) and (_marked(out) or _locked(out)):
            out = base + (" (更新).pdf" if n == 1 else " (更新%d).pdf" % n)
            n += 1
        if n > 1:
            print("  ! 原 PDF 有標註或正開著 → 另存", os.path.basename(out))
        fig.savefig(out); fig.savefig(base + "_preview.png", dpi=200); plt.close(fig)
        print("  saved", out)
        if layers:
            for q in ("line", "furn", "poche", "anno"):
                f = self.draw((q,), frame=False)
                f.savefig("%s_PS_%s.png" % (base, q), dpi=300, transparent=True); plt.close(f)
            print("  saved PS layers (300 dpi, 同畫布)")


def _marked(p):
    """PDF 裡有使用者的註解？讀不到（沒裝 pymupdf）就當作有，寧可另存"""
    try:
        import fitz
        with fitz.open(p) as d:
            return any(True for g in d for _ in g.annots())
    except Exception:
        return True


def _locked(p):
    try:
        open(p, "ab").close()
        return False
    except PermissionError:
        return True


if __name__ == "__main__":
    plt.rcParams["font.sans-serif"] = ["Arial", "Microsoft JhengHei", "Noto Sans CJK TC", "DejaVu Sans"]
    plt.rcParams["font.family"] = "sans-serif"
    plt.rcParams["pdf.fonttype"] = 42
    av, d = sys.argv[1:], "."
    if "--dir" in av:
        i = av.index("--dir"); d = av[i + 1]; del av[i:i + 2]
    fl = {k: k in av for k in ("--nogrid", "--check", "--layers")}
    av = [a for a in av if a not in fl]
    for s in av or list(json.load(open(os.path.join(d, "project.json"), encoding="utf-8"))["section"]["cuts"]):
        Sheet(d, s, not fl["--nogrid"]).save(fl["--layers"], fl["--check"])
