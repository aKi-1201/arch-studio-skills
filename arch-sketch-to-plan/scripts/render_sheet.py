# -*- coding: utf-8 -*-
"""DXF → 實際比例向量 PDF ＋ 同版面 300 dpi 透明 PNG 圖層（給 Photoshop 上色）。

    from render_sheet import render
    info = render("1F_PLAN.dxf", frame, scale=100, window=((-8, -31), (32, 5)),
                  out_pdf="out/1F_PLAN_S1-100.pdf", png_prefix="out/png/1F_PLAN",
                  title="1F PLAN", page=None)              # page=None：版面 = 圖框 + 邊 + 下方標題列
    render(..., page="A3L")                                # A3 橫式；放不下會報錯（不偷偷縮比例）

- 讀 DXF 後先把所有圖元轉回局部座標（以 frame 的地界邊為水平），所以斜基地的平面會轉正，指北針指向真北。
- PNG 圖層（同一畫布，可直接疊）：_0_ALL、_1_LINES（無花紋、無文字符號）、_2_PAVING-PATTERN、_3_TEXT-SYMBOLS、
  （有 shadow 時）_4_SHADOW。
- 回傳 info（頁面、圖框、每公尺像素、圖框左上角像素位置）並寫 <pdf>.json，兩次輸出可用 px_offset() 算平移。
"""
import json
import math
import os

import ezdxf
from ezdxf.math import Matrix44
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager as fm
from matplotlib.patches import Polygon as MPoly, Circle, Rectangle
from ezdxf.addons.drawing import RenderContext, Frontend
from ezdxf.addons.drawing.matplotlib import MatplotlibBackend
from ezdxf.addons.drawing.config import Configuration, BackgroundPolicy, ColorPolicy, LineweightPolicy, LinePolicy

FONT_DIR = r"C:\Windows\Fonts"
def _font(name, fallback=None):
    p = os.path.join(FONT_DIR, name)
    return fm.FontProperties(fname=p) if os.path.exists(p) else fm.FontProperties(family=fallback or "sans-serif")
F_EN, F_ENB, F_CJK = _font("arial.ttf"), _font("arialbd.ttf"), _font("msjh.ttc")
plt.rcParams["pdf.fonttype"] = 42
CAP = 1.0 / 0.716                       # Arial：大寫字高 → em
PAGES = {"A4": (297, 210), "A3": (420, 297), "A2": (594, 420), "A1": (841, 594), "A0": (1189, 841)}
PATTERN_LAYERS = {"L-PAVE-PTRN", "L-SITE-GRATE", "C-PRKG-STRP", "L-PLNT-GC"}
GREY_L, GREY_P, GREY_X = "#8c8c8c", "#b4b4b4", "#6e6e6e"


def is_symbol(L):
    return L.startswith(("A-SECT", "A-ANNO", "Z-"))


class Style:
    """各圖層出圖線寬（mm）與顏色。site=True：配置圖（1/200 以上），建築內部線一律細、屋頂外輪廓加粗"""
    def __init__(self, site=False):
        self.site = site

    def lw(self, L, lw_dxf):
        s = self.site
        table = {"A-ROOF-OUTL": 0.6, "A-SECT": 0.5, "A-SECT-LINE": 0.18, "A-SITE": 0.35, "A-OVHD": 0.18,
                 "A-ANNO-SYMB": 0.18, "A-ANNO-LEVL": 0.18, "A-ANNO-OPEN": 0.13, "A-WALL-LGT": 0.25,
                 "A-AREA": 0.35, "Z-PEND": 0.35, "Z-PROP": 0.35, "A-GRID": 0.13, "A-GRID-IDEN": 0.18,
                 "A-FLOR-LEVL": 0.2, "X-ROAD-EDGE": 0.18, "L-PLNT-CNPY": 0.2, "L-PLNT-CNPY-OVHD": 0.13,
                 "L-PAVE-EDGE": 0.13, "L-PAVE-PTRN": 0.05, "L-SITE-GRATE": 0.09, "A-ANNO-DIMS": 0.13}
        if L in table:
            return table[L]
        if L.startswith(("S-STRS", "A-FLOR-STRS", "A-FLOR-HRAL", "A-RAIL")): return 0.13
        if s and L.startswith(("A-FLOR", "A-ROOF", "A-WALL", "S-BEAM", "S-COLS")): return 0.25
        if L == "A-WALL" or (L.startswith("A-WALL") and lw_dxf >= 35): return 0.5
        if L.startswith("A-WALL-PRTN"): return 0.35
        if L.startswith("S-COLS"): return 0.35
        if lw_dxf >= 35: return 0.5
        if lw_dxf >= 25: return 0.4 if L.startswith(("A-WALL", "A-FLOR", "A-ROOF", "S-")) else 0.3
        if L.startswith("A-GLAZ"): return 0.13
        if L.startswith("A-DOOR"): return 0.18
        if L.startswith(("A-FURN", "A-PFIX")): return 0.13
        if L.startswith("X-"): return 0.13
        if L.startswith(("L-", "C-")): return 0.09
        return 0.13

    def color(self, L):
        if L == "A-SECT-MASK": return "#ffffff"
        if L == "A-POCHE-LGT": return "#9a9a9a"
        if L == "A-ANNO-VOID-ABV": return "#8a8a8a"
        if L == "A-ANNO-OTHR": return "#a6a6a6"              # 非本層物件（下層空橋、annex 屋頂、1F 輪廓）：淡灰（P2 使用者 2026-11-23）          # 下層挑高 X：淡灰（P2 使用者 2026-11-20）
        if L == "Z-PEND": return "#d40000"
        if L == "Z-PROP": return "#b000b0"
        if L in ("A-AREA", "A-ANNO-AREA"): return "#1f4fbf"
        if L.startswith("L-PAVE-PTRN"): return GREY_P
        if L.startswith("X-"): return GREY_X
        if L.startswith(("L-", "C-PRKG")) and not L.startswith("L-PLNT-CNPY"): return GREY_L
        if L in ("A-ANNO-NOTE",): return "#333333"
        return "#000000"


# ---------------------------------------------------------------- DXF → 局部座標
def to_local_doc(doc, frame):
    """把模型空間所有圖元轉成「局部座標 × unit」（原點 = 框架原點、地界邊水平）。轉不動的圖元先炸開再轉。"""
    m = Matrix44.translate(-frame.origin[0], -frame.origin[1], 0) @ Matrix44.z_rotate(-math.radians(frame.angle))
    msp = doc.modelspace()
    for e in list(msp):
        try:
            e.transform(m)
        except Exception:
            try:
                for v in e.virtual_entities():
                    v.transform(m)
                    msp.add_entity(v)
                msp.delete_entity(e)
            except Exception:
                msp.delete_entity(e)
    return doc


def draw_geometry(ax, doc, style, flt=None):
    cfg = Configuration(background_policy=BackgroundPolicy.OFF, color_policy=ColorPolicy.COLOR,
                        lineweight_policy=LineweightPolicy.ABSOLUTE, lineweight_scaling=1.0, min_lineweight=0.05,
                        line_policy=LinePolicy.ACCURATE, min_dash_length=1.0)
    fe = Frontend(RenderContext(doc), MatplotlibBackend(ax, adjust_figure=False), config=cfg)

    def ov(ent, prop):
        L = ent.dxf.layer if ent.dxf.hasattr("layer") else ""
        try:
            prop.lineweight = style.lw(L, ent.dxf.get("lineweight", -1))
        except Exception:
            pass
        prop.color = style.color(L)
    fe.push_property_override_function(ov)

    def f(e):
        if e.dxftype() in ("TEXT", "MTEXT", "ATTRIB", "ATTDEF"):
            return False
        return flt(e) if flt else True
    fe.draw_layout(doc.modelspace(), finalize=False, filter_func=f)


H_ALIGN = {0: "left", 1: "center", 2: "right", 3: "left", 4: "center", 5: "left"}
V_ALIGN = {0: "baseline", 1: "bottom", 2: "center", 3: "top"}


def draw_texts(ax, doc, scale, unit, style, min_pt=2.5, flt=None):
    """文字自己畫（控制字型：英文 Arial、中文微軟正黑）；字高 = DXF 字高（圖面單位）換算到紙上"""
    pt_per_du = 72.0 / 25.4 * 1000.0 / scale / unit
    for e in doc.modelspace():
        t = e.dxftype()
        if t not in ("TEXT", "MTEXT") or (flt and not flt(e)):
            continue
        try:
            if t == "TEXT":
                s = e.dxf.text; h = e.dxf.height
                hal, val = e.dxf.get("halign", 0), e.dxf.get("valign", 0)
                ha, va = H_ALIGN.get(hal, "left"), V_ALIGN.get(val, "baseline")
                if hal == 4: ha, va = "center", "center"
                p = e.dxf.align_point if (hal or val) and e.dxf.hasattr("align_point") else e.dxf.insert
                rot = e.dxf.get("rotation", 0.0); sty = e.dxf.get("style", "")
            else:
                s = e.plain_text(); h = e.dxf.char_height; ap = e.dxf.get("attachment_point", 1)
                ha = ["left", "center", "right"][(ap - 1) % 3]; va = ["top", "center", "bottom"][(ap - 1) // 3]
                p = e.dxf.insert; rot = e.dxf.get("rotation", 0.0); sty = e.dxf.get("style", "")
                if e.dxf.hasattr("text_direction"):
                    d = e.dxf.text_direction; rot = math.degrees(math.atan2(d[1], d[0]))
        except Exception:
            continue
        if not s.strip():
            continue
        cjk = any(ord(ch) > 0x2E80 for ch in s)
        bold = sty.upper().endswith("_B") or "BOLD" in sty.upper()
        fp = F_CJK if cjk else (F_ENB if bold else F_EN)
        size = h * pt_per_du * (1.0 if cjk else CAP)
        if size < min_pt:
            continue
        txt = ax.text(p[0], p[1], s, fontsize=size, ha=ha, va=va, rotation=rot, rotation_mode="anchor",
                      fontproperties=fp, color=style.color(e.dxf.layer) if e.dxf.layer.startswith("Z-") else "black",
                      clip_on=True)
        txt.set_zorder(1e7)                    # ezdxf 依圖元順序遞增 zorder；文字一律最上層（不被白底、塗黑蓋住）


# ---------------------------------------------------------------- 圖紙元素
def _txt(pa, x, y, s, size, bold=False, ha="left", va="baseline", color="black"):
    fp = F_CJK if any(ord(ch) > 0x2E80 for ch in s) else (F_ENB if bold else F_EN)
    pa.text(x, y, s, fontsize=size, fontproperties=fp, ha=ha, va=va, color=color)


def scale_bar(pa, x, y, scale, max_len=None):
    marks = {50: [0, 1, 2, 5], 100: [0, 1, 2, 5, 10], 200: [0, 2, 5, 10, 20], 500: [0, 5, 10, 25, 50]}.get(scale, [0, 1, 2, 5, 10])
    while max_len and marks[-1] * 1000 / scale > max_len and len(marks) > 3:
        marks = marks[:-1]
    L = [m * 1000 / scale for m in marks]
    for i in range(len(L) - 1):
        pa.add_patch(Rectangle((x + L[i], y), L[i + 1] - L[i], 1.8, facecolor="black" if i % 2 == 0 else "white",
                               edgecolor="black", lw=0.5))
    for m, l in zip(marks, L):
        _txt(pa, x + l, y + 3.0, str(m), 7, ha="center")
    _txt(pa, x + L[-1] + 2.5, y + 0.1, "m", 7)


def north(pa, cx, cy, north_deg, r=7.0):
    pa.add_patch(Circle((cx, cy), r, fill=False, lw=0.7))
    a = math.radians(north_deg); u = (math.cos(a), math.sin(a)); n = (-u[1], u[0])
    tip = (cx + u[0] * r * 1.18, cy + u[1] * r * 1.18)
    bl = (cx - u[0] * r * .7 + n[0] * r * .4, cy - u[1] * r * .7 + n[1] * r * .4)
    br = (cx - u[0] * r * .7 - n[0] * r * .4, cy - u[1] * r * .7 - n[1] * r * .4)
    mid = (cx - u[0] * r * .3, cy - u[1] * r * .3)
    pa.add_patch(MPoly([tip, bl, mid], closed=True, facecolor="black", edgecolor="black", lw=0.5))
    pa.add_patch(MPoly([tip, mid, br], closed=True, facecolor="white", edgecolor="black", lw=0.5))
    _txt(pa, cx + u[0] * r * 1.6, cy + u[1] * r * 1.6, "N", 10, bold=True, ha="center", va="center")


def _savefig(fig, path, **kw):
    """檔案被開著（PDF 閱讀器、PS 鎖住）時改存「(更新)」檔名，回傳實際路徑"""
    root, ext = os.path.splitext(path)
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    for alt in ("", " (更新)", " (更新2)", " (更新3)"):
        p = root + alt + ext
        try:
            open(p, "ab").close()
            fig.savefig(p, **kw)
            return p
        except PermissionError:
            continue
    raise PermissionError("無法寫入 %s（檔案開著？）" % path)


# ---------------------------------------------------------------- 主程式
def render(dxf, frame, scale, window, out_pdf=None, png_prefix=None, title="", page=None, project="",
           notes=(), modes=("all", "lines", "pattern", "text"), shadow=None, dpi=300,
           margins=None, strip=30.0, site=None, show_north=True):
    """window = ((x0, y0), (x1, y1)) 局部座標 m（要出現在圖上的範圍）。
    page: None（版面 = 圖框 + 邊 + 下方 30 mm 標題列）或 'A3L'、'A3P'、'A1L'…（標題欄放右下角白底方框）。
    show_north=False：不畫指北針（單元還沒放進基地、方位未定時）。
    shadow: 局部座標 m 的 shapely 幾何（配置圖陰影），輸出 _4_SHADOW 圖層。"""
    doc = ezdxf.readfile(dxf) if isinstance(dxf, str) else dxf
    doc.header["$LTSCALE"] = 1.0
    to_local_doc(doc, frame)
    u = frame.unit
    style = Style(site=(scale >= 200) if site is None else site)
    (x0, y0), (x1, y1) = window
    w, h = (x1 - x0) * 1000.0 / scale, (y1 - y0) * 1000.0 / scale             # 圖框（mm）
    if page is None:
        m = margins or (12.0, 12.0, 12.0, 12.0)                               # 左、上、右、下
        PW, PH = w + m[0] + m[2], h + m[1] + m[3] + strip
        ax_rect = (m[0], m[3] + strip, w, h)                                  # 左下角 x, y, 寬, 高（mm）
    else:
        name, orient = page[:2], page[2:] or "L"
        PW, PH = PAGES[name] if orient == "L" else PAGES[name][::-1]
        m = margins or (5.0, 4.0, 5.0, 4.0)
        aw, ah = PW - m[0] - m[2], PH - m[1] - m[3]
        if w > aw + 1e-6 or h > ah + 1e-6:
            raise ValueError("1/%d 的圖框 %.0f×%.0f mm 放不下 %s（可用 %.0f×%.0f mm）。請縮小 window，"
                             "或換紙張；不要改比例。" % (scale, w, h, page, aw, ah))
        ax_rect = (m[0], PH - m[1] - h, w, h)
    info = {"scale": scale, "page_mm": [PW, PH], "axes_mm": list(ax_rect), "window": [list(window[0]), list(window[1])],
            "dpi": dpi, "px_per_m": dpi / 25.4 * 1000.0 / scale,
            # 圖框左上角在 PNG 中的像素位置（由左上起算）
            "window_topleft_px": [ax_rect[0] * dpi / 25.4, (PH - ax_rect[1] - ax_rect[3]) * dpi / 25.4],
            "png_size": [int(PW / 25.4 * dpi), int(PH / 25.4 * dpi)], "outputs": {}}

    flts = {"all": None,
            "lines": lambda e: e.dxf.layer not in PATTERN_LAYERS and not is_symbol(e.dxf.layer),
            "pattern": lambda e: e.dxf.layer in PATTERN_LAYERS,
            "text": lambda e: is_symbol(e.dxf.layer),
            "shadow": lambda e: False}
    names = {"all": "_0_ALL", "lines": "_1_LINES", "pattern": "_2_PAVING-PATTERN", "text": "_3_TEXT-SYMBOLS", "shadow": "_4_SHADOW"}
    run = list(modes) + (["shadow"] if shadow is not None else [])
    for mode in run:
        if mode != "all" and not png_prefix:
            continue
        fig = plt.figure(figsize=(PW / 25.4, PH / 25.4))
        pa = fig.add_axes([0, 0, 1, 1]); pa.set_xlim(0, PW); pa.set_ylim(0, PH); pa.axis("off"); pa.patch.set_alpha(0)
        ax = fig.add_axes([ax_rect[0] / PW, ax_rect[1] / PH, ax_rect[2] / PW, ax_rect[3] / PH])
        ax.axis("off"); ax.patch.set_alpha(0)
        if mode != "shadow":
            draw_geometry(ax, doc, style, flts[mode])
        if mode in ("all", "text"):
            draw_texts(ax, doc, scale, u, style)
        if mode in ("shadow", "all") and shadow is not None:
            for g in ([shadow] if shadow.geom_type == "Polygon" else list(shadow.geoms)):
                ax.add_patch(MPoly([(x * u, y * u) for x, y in g.exterior.coords], closed=True, facecolor="black",
                                   edgecolor="none", lw=0, alpha=1.0 if mode == "shadow" else 0.25, zorder=0.5))
                for r in g.interiors:
                    ax.add_patch(MPoly([(x * u, y * u) for x, y in r.coords], closed=True, facecolor="white",
                                       edgecolor="none", lw=0, zorder=0.6))
        ax.set_xlim(x0 * u, x1 * u); ax.set_ylim(y0 * u, y1 * u)
        if mode in ("all", "text"):                         # 標題欄畫在最上層的另一張 axes（白底才蓋得住圖面）
            tb = fig.add_axes([0, 0, 1, 1]); tb.set_xlim(0, PW); tb.set_ylim(0, PH); tb.axis("off"); tb.patch.set_alpha(0)
            _title(tb, PW, PH, page, m, strip, title, scale, frame.north if show_north else None, project, notes)
        if mode == "all" and out_pdf:
            info["outputs"]["pdf"] = _savefig(fig, out_pdf)
        if png_prefix:
            info["outputs"][mode] = _savefig(fig, png_prefix + names[mode] + ".png", dpi=dpi, transparent=True)
        plt.close(fig)
    if out_pdf:
        with open(os.path.splitext(out_pdf)[0] + ".render.json", "w", encoding="utf-8") as f:
            json.dump(info, f, ensure_ascii=False, indent=1)
    return info


def _title(pa, PW, PH, page, m, strip, title, scale, north_deg, project, notes):
    if page is None:                                      # 下方標題列
        y0 = m[3] + 4.0
        pa.plot([m[0], PW - m[2]], [m[3] + strip - 4.0] * 2, color="black", lw=0.8)
        _txt(pa, m[0], y0 + 9.5, title, 22, bold=True)
        _txt(pa, m[0], y0 + 2.0, "SCALE 1/%d" % scale, 10)
        scale_bar(pa, m[0] + 120.0, y0 + 5.0, scale, max_len=PW - m[2] - m[0] - 145.0)     # 窄圖幅自動縮短，不壓到指北針
        if north_deg is not None:
            north(pa, PW - m[2] - 10.0, y0 + 9.0, north_deg)
        _txt(pa, PW - m[2] - 26.0, y0 + 13.0, project, 8, bold=True, ha="right")
        for i, s in enumerate(notes):
            _txt(pa, PW - m[2] - 26.0, y0 + 7.5 - i * 4.2, s, 6.5, ha="right", color="#333333")
    else:                                                 # 右下角標題欄（白底，可蓋在圖框內的空白處）
        TW, TH = 64.0, 40.0
        x0, y0 = PW - m[2] - TW, m[3]
        pa.add_patch(Rectangle((x0 - 2.0, y0), TW + 2.0, TH, facecolor="white", edgecolor="none", zorder=0.5))
        pa.plot([x0, x0 + TW], [y0 + TH - 1.0] * 2, color="black", lw=0.8, zorder=2)
        _txt(pa, x0, y0 + 27.5, title, 20, bold=True)
        _txt(pa, x0, y0 + 21.0, "SCALE 1/%d" % scale, 9)
        scale_bar(pa, x0, y0 + 11.0, scale, max_len=TW - 10.0)
        if north_deg is not None:
            north(pa, x0 + TW - 8.0, y0 + 25.0, north_deg, r=6.0)
        _txt(pa, x0, y0 + 2.5, project, 6.5, bold=True)


def px_offset(info_a, info_b):
    """同比例的兩次輸出：B 的 PNG 像素 = A 的 PNG 像素 + 回傳值（兩張畫同一個局部座標點時）"""
    assert abs(info_a["px_per_m"] - info_b["px_per_m"]) < 1e-6, "比例不同，不能只靠平移對齊"
    k = info_a["px_per_m"]
    (ax0, _), (_, ay1) = info_a["window"]; (bx0, _), (_, by1) = info_b["window"]
    ta, tb = info_a["window_topleft_px"], info_b["window_topleft_px"]
    dx = (tb[0] - (bx0 - ax0) * k) - ta[0]
    dy = (tb[1] + (by1 - ay1) * k) - ta[1]
    return round(dx, 2), round(dy, 2)
