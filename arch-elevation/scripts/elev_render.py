# -*- coding: utf-8 -*-
"""elev_<side>_geom.json → 實際比例 PDF ＋ 預覽 PNG（＋ Photoshop 圖層）
    python -B -X utf8 elev_render.py S W [--style line|tone|sky] [--layers] [--dir 路徑]
比例、紙張讀 project.json elevation.scale / paper；放不下就報錯，不偷改比例。使用者在 PDF 上畫過標註、或正開著 → 另存「(更新)」。
--layers：線、玻璃、陰影、植栽、標註各一張 300 dpi 透明 PNG，同一個畫布大小（Photoshop 疊起來就對齊）。
"""
import json
import os
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import PathPatch, Rectangle
from matplotlib.path import Path

PT = 72 / 25.4
PAPERS = {"A4": (297, 210), "A3": (420, 297), "A2": (594, 420), "A1": (841, 594)}
# 線寬 mm、顏色：整體細而偏灰，靠深淺分前後；最黑最粗的只有地面線與突出量體
LINE = {"E-GRND": (.35, "#111111"), "E-OUT1": (.35, "#111111"), "E-OUT2": (.25, "#2e2e2e"), "E-OUT3": (.15, "#6a6a6a"), "E-NEAR": (.13, "#3c3c3c"), "E-MID": (.09, "#6e6e6e"), "E-FAR": (.06, "#a5a5a5"),
        "E-GLAZ": (.06, "#555555"), "E-WIN": (.08, "#2e2e2e"), "E-WIN-P": (.05, "#5a5a5a"), "E-WIN-FAR": (.05, "#8c8c8c"), "E-WIN-P-FAR": (.04, "#a8a8a8"), "E-GRAIL": (.05, "#6a6a6a"), "E-GRAIL-FAR": (.04, "#b4b4b4"),
        "E-RAIL": (.05, "#666666"), "E-RAIL-FAR": (.04, "#b4b4b4"), "E-NB": (.09, "#8c8c8c"), "E-PLNT": (.05, "#6a6a6a"), "E-TREE": (.07, "#3c3c3c"), "E-LEVL": (.13, "#000000"), "E-DIMS": (.09, "#000000"), "E-GRID": (.06, "#888888")}
ORDER = ["E-FAR", "E-RAIL-FAR", "E-GRAIL-FAR", "E-WIN-P-FAR", "E-WIN-FAR", "E-GLAZ", "E-WIN-P", "E-WIN", "E-GRAIL", "E-RAIL", "E-MID", "E-NEAR", "E-OUT3", "E-OUT2", "E-OUT1"]
STYLES = {
    # 白底細線：評圖用。玻璃兩種很接近的淡藍灰，陰影中灰
    "line": dict(bg=None, body=None, L="#f1f4f6", D="#e5e9ec", glass="#eef2f4", grail=("#e3eaee", .85), cast=("#6e6e6e", .55), shade=("#9a9a9a", .60), nb=("#ececec", 1.0), nbline=None, plant="#ffffff", ink="#000000"),
    # 牆面上淡灰、玻璃留白：量體前後關係更明顯（牆是主角時用）
    "tone": dict(bg=None, body="#efefee", L="#ffffff", D="#f1f3f4", glass="#ffffff", grail=("#ffffff", .7), cast=("#6e6e6e", .50), shade=("#8a8a8a", .60), nb=("#f6f6f6", 1.0), nbline=None, plant="#ffffff", ink="#000000"),
    # 灰藍天空＋白色建築：海報、簡報用。看得穿的地方露出天空
    "sky": dict(bg="#8397AA", body="#ffffff", L="#E5E5E3", D="#C6C6C4", glass="#E5E5E3", grail=("#F3F3F1", .62), cast=("#4A4F57", .42), shade=("#6A7079", .50), nb=("#FFFFFF", .30), nbline="#ffffff", plant="#DDE3D8", ink="#ffffff"),
}


class Sheet:
    def __init__(self, folder, side, style=None):
        rd = lambda n: json.load(open(os.path.join(folder, n), encoding="utf-8"))
        self.dir, self.side, self.G, self.cfg = folder, side, rd("elev_%s_geom.json" % side), rd("project.json")
        E = self.cfg.get("elevation", {})
        self.style = style or E.get("style", "line")
        self.st = dict(STYLES[self.style], **E.get("style_override", {}))
        self.line = {k: tuple(v) for k, v in dict(LINE, **E.get("line_override", {})).items()}
        self.scale, self.paper = E.get("scale", 200), E.get("paper", "A3")
        self.PW, self.PH = PAPERS[self.paper]
        self.mm = 1000.0 / self.scale
        self.model = rd("model.json") if os.path.exists(os.path.join(folder, "model.json")) else None
        self.key_z = E.get("key_plan_z")
        self.label = E.get("label", self.cfg.get("name", ""))
        self._fit()

    def _fit(self):
        G, us, vs = self.G, [], []
        for c in [c for ls in G["lines"].values() for c in ls] + [G["ground"]] + [c for _, c in G["anno"]] + [c for p in G["plants"] for c in p[2]]:
            us += [q[0] for q in c]; vs += [q[1] for q in c]
        for x, y, s, h, al, _ in G["texts"]:
            w = len(s) * h * .55 / self.mm
            us += [x - (0 if al == "left" else w / 2), x + (w if al == "left" else w / 2)]; vs += [y, y + h / self.mm]
        self.box = min(us), min(vs), max(us), max(vs)
        w, h = (self.box[2] - self.box[0]) * self.mm, (self.box[3] - self.box[1]) * self.mm
        x0, x1, y0, y1 = 14.0, self.PW - 14.0, 35.0, self.PH - 14.0
        if w > x1 - x0 or h > y1 - y0:
            need = next((p for p in ("A3", "A2", "A1") if w <= PAPERS[p][0] - 28 and h <= PAPERS[p][1] - 49), None)
            raise SystemExit("1/%d 放不下 %s：圖面 %.0f × %.0f mm。可以改 %s、縮短 neighbour_width，或跟使用者確認換比例" % (self.scale, self.paper, w, h, need or "拆成兩張"))
        self.key = self.model is not None and w + 2 * 46 <= x1 - x0
        if self.key:
            x1 -= 46
        self.ox, self.oy = x0 + (x1 - x0 - w) / 2, y0 + (y1 - y0 - h) / 2
        print("[%s] 圖面 %.0f × %.0f mm，1/%d %s" % (self.side, w, h, self.scale, self.paper))

    def P(self, u, v):
        return self.ox + (u - self.box[0]) * self.mm, self.oy + (v - self.box[1]) * self.mm

    def fill(self, ax, rings, c, a=1.0, z=1):
        v, k = [], []
        for r in rings:
            v += [self.P(*q) for q in r]; k += [Path.MOVETO] + [Path.LINETO] * (len(r) - 2) + [Path.CLOSEPOLY]
        ax.add_patch(PathPatch(Path(v, k), fc=c, ec="none", lw=0, alpha=a, zorder=z))

    def ln(self, ax, c, layer, z=5, color=None, **kw):
        w, col = self.line[layer]
        xs, ys = zip(*[self.P(*q) for q in c])
        ax.plot(xs, ys, color=color or col, lw=w * PT, zorder=z, solid_capstyle="butt", solid_joinstyle="miter", **kw)

    def draw(self, parts=("bg", "glass", "shadow", "line", "plant", "anno"), frame=True):
        G, s = self.G, self.st
        fig = plt.figure(figsize=(self.PW / 25.4, self.PH / 25.4))
        ax = fig.add_axes([0, 0, 1, 1]); ax.set_xlim(0, self.PW); ax.set_ylim(0, self.PH); ax.axis("off")
        if "bg" in parts:
            if s["bg"]:
                gy = self.P(0, 0)[1]
                ax.add_patch(Rectangle((0, gy), self.PW, self.PH - gy, fc=s["bg"], ec="none", zorder=0))
            for r in G["nb"]:
                self.fill(ax, r, *s["nb"], z=1)
            if s["body"]:
                for r in G["body"]:
                    self.fill(ax, r, s["body"], z=1.5)
        if "glass" in parts:
            for r, far in G["glass"]:
                self.fill(ax, r, s["glass"], .6 if far else 1, 2)
            for r, t, far in G["panes"]:
                self.fill(ax, r, s[t], .6 if far else 1, 2.1)
            for r, far in G["grail"]:
                self.fill(ax, r, s["grail"][0], s["grail"][1] * (.5 if far else 1), 2.2)
        if "shadow" in parts:
            for r, far in G["cast"]:
                self.fill(ax, r, s["cast"][0], s["cast"][1] * (.5 if far else 1), 3)
            for r, far in G["shade"]:
                self.fill(ax, r, s["shade"][0], s["shade"][1] * (.6 if far else 1), 3.1)
        if "line" in parts:
            for c in G["lines"].get("E-NB", []):
                self.ln(ax, c, "E-NB", 1.2, s["nbline"])
            for i, k in enumerate(ORDER):
                for c in G["lines"].get(k, []):
                    self.ln(ax, c, k, 4 + i * .01)
        if "plant" in parts:
            for i, (ms, a, ls, k) in enumerate(G["plants"]):
                for r in ms:
                    self.fill(ax, r, s["plant"], a, 6 + i * .001)
                for c in ls:
                    self.ln(ax, c, k, 6.0005 + i * .001)
        if "line" in parts:
            self.ln(ax, G["ground"], "E-GRND", 8)
        if "anno" in parts:
            above = lambda y: s["ink"] if y > -0.05 else "#000000"              # 天空底：地面以上白字，以下黑字
            for k, c in G["anno"]:
                self.ln(ax, c, k, 9, above(c[0][1]) if s["bg"] else None, **({"dashes": (6, 2, 1, 2)} if k == "E-GRID" else {}))
            for x, y, t, h, al, bold in G["texts"]:
                px, py = self.P(x, y)
                ax.text(px, py, t, fontsize=h * PT * .95, ha={"left": "left", "center": "center", "vert": "right"}[al], va="center" if al == "vert" else "bottom", rotation=90 if al == "vert" else 0,
                        fontweight="bold" if bold else "normal", color=above(y) if s["bg"] else "#000000", zorder=9)
            if frame:
                self.strip(ax)
            if self.key:
                self.key_plan(ax)
        return fig

    def strip(self, ax):
        x0, x1 = 14.0, self.PW - 14.0
        ax.add_patch(Rectangle((5, 5), self.PW - 10, self.PH - 10, fc="none", ec="black", lw=.5 * PT, zorder=10))
        ax.plot([x0, x1], [31, 31], color="black", lw=.6 * PT)
        ax.text(x0, 20, self.G["title"], fontsize=6 * PT, fontweight="bold")
        ax.text(x0, 14, "SCALE 1/%d" % self.scale, fontsize=2.6 * PT)
        ax.text(x1, 14, self.label, fontsize=2.6 * PT, fontweight="bold", ha="right")
        bx, ms = x0 + 96, [0, 1, 2, 5, 10]
        for i, (a, b) in enumerate(zip(ms, ms[1:])):
            ax.add_patch(Rectangle((bx + a * self.mm, 20.5), (b - a) * self.mm, 1.2, fc="black" if i % 2 == 0 else "white", ec="black", lw=.15 * PT))
        for m in ms:
            ax.text(bx + m * self.mm, 22.5, "%d%s" % (m, " m" if m == 10 else ""), fontsize=1.9 * PT, ha="center")

    def key_plan(self, ax):
        """索引平面：某一高度切到的牆柱＋看的方向箭頭"""
        M, z = self.model, self.key_z
        zs = sorted(set(f["z"] for f in M["floors"] if f["z"] > -0.01))
        z = (zs[len(zs) // 2 - 1 if len(zs) > 1 else 0] + 1.0) if z is None else z
        segs = [(w["a"], w["b"], w["t"]) for w in M["walls"] if w["zb"] <= z < w["zt"]] + [([c["c"][0] - c["w"] / 2, c["c"][1]], [c["c"][0] + c["w"] / 2, c["c"][1]], c["d"]) for c in M["columns"] if c["zb"] <= z < c["zt"]]
        if not segs:
            return
        xs, ys = [p[0] for s in segs for p in s[:2]], [p[1] for s in segs for p in s[:2]]
        k = 30.0 / max(max(xs) - min(xs), max(ys) - min(ys))
        cx, cy, ox, oy = (max(xs) + min(xs)) / 2, (max(ys) + min(ys)) / 2, self.PW - 14 - 22, self.PH - 14 - 24
        for a, b, t in segs:
            ax.plot([ox + (p[0] - cx) * k for p in (a, b)], [oy + (p[1] - cy) * k for p in (a, b)], color="#333", lw=max(t * k, .15) * PT, solid_capstyle="butt")
        ax.text(ox, oy - (max(ys) - min(ys)) / 2 * k - 13, "KEY PLAN", fontsize=1.9 * PT, fontweight="bold", ha="center")
        d = self.G["d"]
        r = [abs(d[0]) * (max(xs) - min(xs)) / 2 * k + abs(d[1]) * (max(ys) - min(ys)) / 2 * k + v for v in (2, 7)]
        ax.annotate("", xy=(ox - d[0] * r[0], oy - d[1] * r[0]), xytext=(ox - d[0] * r[1], oy - d[1] * r[1]), arrowprops=dict(arrowstyle="-|>", lw=.35 * PT, color="black", mutation_scale=6))

    def save(self, layers=False):
        base = os.path.join(self.dir, "ELEVATION_%s_S1-%d_%s%s" % (self.G["title"].split()[0], self.scale, self.paper, "" if self.style == "line" else "_" + self.style))
        fig, out = self.draw(), base + ".pdf"
        if os.path.exists(out) and (_marked(out) or _locked(out)):
            out = base + " (更新).pdf"
            print("  ! 原 PDF 有標註或正開著 → 另存", os.path.basename(out))
        fig.savefig(out); fig.savefig(base + "_preview.png", dpi=150); plt.close(fig)
        print("  saved", out)
        if layers:
            for n in ("bg", "glass", "shadow", "line", "plant", "anno"):
                f = self.draw((n,), frame=False)
                f.savefig("%s_PS_%s.png" % (base, n), dpi=300, transparent=True); plt.close(f)
            print("  saved PS layers (300 dpi, 同畫布)")


def _marked(p):
    """PDF 裡有使用者的註解？讀不到（沒裝 pymupdf）就當作有，寧可另存"""
    try:
        import fitz
    except ImportError:
        return True
    try:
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
    av, d, st, lay = sys.argv[1:], ".", None, False
    for k in ("--dir", "--style"):
        if k in av:
            i = av.index(k); v = av[i + 1]; del av[i:i + 2]
            d, st = (v, st) if k == "--dir" else (d, v)
    if "--layers" in av:
        av.remove("--layers"); lay = True
    for s in av or ["S"]:
        Sheet(d, s.upper(), st).save(lay)
