# -*- coding: utf-8 -*-
"""組合預覽：每片依 place() 擺回 3D，畫兩個軸測角度，檢查各片接得起來（缺片、浮空、穿插一眼就看得出來）。

  from preview3d import render
  render(model, "pv3d.png", views=((30, 125, "東北向"), (34, -55, "西南向")))
"""
import os
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager
from mpl_toolkits.mplot3d.art3d import Poly3DCollection, Line3DCollection

PAL = ["#cfe0f5", "#f5e3cf", "#d9efd5", "#f2d7e6", "#e8e8c8", "#e0d8f2"]


def _cjk():
    for f in (r"C:\Windows\Fonts\msjh.ttc", r"C:\Windows\Fonts\NotoSansTC-VF.ttf"):
        if os.path.exists(f):
            font_manager.fontManager.addfont(f)
            return font_manager.FontProperties(fname=f).get_name()
    return None


def draw(ax, model, labels=True):
    groups = sorted({p.group for p in model.P}); gc = {g: PAL[i % len(PAL)] for i, g in enumerate(groups)}
    polys, cols, edges, pts_all = [], [], [], []
    for p in model.P:
        faces = []
        if p.place is not None:
            faces.append(([p.place(u, v) for u, v in p.outline], [[p.place(u, v) for u, v in h] for h in p.holes]))
        for pv in (p.preview or []):
            faces.append((pv, []))
        for pts, holes in faces:
            polys.append(pts); pts_all += pts
            cols.append("#cfe8ff" if p.kind == "glass" else gc[p.group])
            for h in holes: edges.append(h + [h[0]])
            if labels:
                c = [sum(q[i] for q in pts) / len(pts) for i in range(3)]
                ax.text(*c, p.pid, fontsize=5.5, color="k", zorder=10)
        for (x, y, z0, z1, w, d) in getattr(p, "posts", []):
            edges.append([(x, y, z0), (x, y, z1)])
    ax.add_collection3d(Poly3DCollection(polys, facecolors=cols, edgecolors="k", linewidths=0.3, alpha=0.85))
    segs = [[(x, y, r.z0), (x, y, r.z0 + r.length)] for r in model.rods for x, y in r.positions]
    if edges:
        ax.add_collection3d(Line3DCollection(edges, colors="r", linewidths=0.4))
    if segs:                                                   # 沒有圓棒時 Line3DCollection 會丟例外
        ax.add_collection3d(Line3DCollection(segs, colors="#555", linewidths=1.2))
    if pts_all:
        xs, ys, zs = zip(*pts_all)
        ax.set_xlim(min(xs), max(xs)); ax.set_ylim(min(ys), max(ys)); ax.set_zlim(0, max(zs))
        ax.set_box_aspect((max(xs) - min(xs), max(ys) - min(ys), max(zs)))
    ax.set_axis_off()


def render(model, out_png, views=((30, 125, "東北向"), (34, -55, "西南向")), dpi=170):
    fam = _cjk()
    if fam: plt.rcParams["font.family"] = fam
    plt.rcParams["axes.unicode_minus"] = False
    fig = plt.figure(figsize=(8.3 * len(views) / 2 + 2, 6.5))
    for i, (el, az, t) in enumerate(views):
        ax = fig.add_subplot(1, len(views), i + 1, projection="3d")
        draw(ax, model); ax.view_init(elev=el, azim=az); ax.set_title(t, fontsize=10)
    fig.subplots_adjust(left=0, right=1, top=0.94, bottom=0, wspace=0.0)
    fig.savefig(out_png, dpi=dpi)
    plt.close(fig)
    return out_png
