# -*- coding: utf-8 -*-
"""草圖照片對位（只用在「描圖紙疊在有比例的基地圖上」那種草圖）。

1) 加像素格線，方便讀出參考點（地界角點）在照片上的位置：
   python sketch_register.py grid photo.jpg grid.png [--step 100]
2) 用 ≥4 組對應點（照片像素 ↔ 局部座標 m）算透視校正，輸出轉正的草圖＋疊上基地線的檢查圖：
   python sketch_register.py register photo.jpg pairs.json out_prefix --project project.json \
          --site site.dxf --layers A-SITE,X-ROAD-EDGE [--ppm 40]
   pairs.json = [{"px": [812, 455], "local": [0.0, 0.0], "name": "地界西北角"}, ...]
   產生 out_prefix_H.json（轉換矩陣＋每點誤差）、out_prefix_rectified.png、out_prefix_check.png
3) 量點：python sketch_register.py measure out_prefix_H.json 1020,640 1188,702 ...

誤差（residual）超過 0.3 m 或檢查圖的基地線對不上 → 參考點讀錯或照片變形太大，不要拿來量尺寸，改問使用者。
即使對位成功，量到的值也只是「草圖上的位置」，關鍵尺寸仍要跟使用者確認。
"""
import argparse
import json
import math
import sys
import numpy as np
from PIL import Image, ImageDraw, ImageFont


def _font(sz):
    try:
        return ImageFont.truetype("arial.ttf", sz)
    except Exception:
        return ImageFont.load_default()


def grid(src, dst, step=100):
    im = Image.open(src).convert("RGB")
    d = ImageDraw.Draw(im); f = _font(max(14, step // 5))
    for x in range(0, im.width, step):
        d.line([(x, 0), (x, im.height)], fill=(255, 0, 0) if x % (step * 5) == 0 else (255, 150, 150), width=1)
        d.text((x + 2, 2), str(x), fill=(255, 0, 0), font=f)
    for y in range(0, im.height, step):
        d.line([(0, y), (im.width, y)], fill=(0, 0, 255) if y % (step * 5) == 0 else (150, 150, 255), width=1)
        d.text((2, y + 2), str(y), fill=(0, 0, 255), font=f)
    im.save(dst)
    print("格線圖：%s（%d×%d px，每格 %d px）" % (dst, im.width, im.height, step))


def homography(src_pts, dst_pts):
    """DLT（座標正規化）：src → dst，回傳 3×3"""
    def norm(P):
        P = np.asarray(P, float); c = P.mean(0); s = math.sqrt(2) / np.mean(np.linalg.norm(P - c, axis=1))
        T = np.array([[s, 0, -s * c[0]], [0, s, -s * c[1]], [0, 0, 1]]); return T, (np.c_[P, np.ones(len(P))] @ T.T)
    Ts, S = norm(src_pts); Td, D = norm(dst_pts)
    A = []
    for (x, y, _), (u, v, _) in zip(S, D):
        A.append([-x, -y, -1, 0, 0, 0, u * x, u * y, u]); A.append([0, 0, 0, -x, -y, -1, v * x, v * y, v])
    _, _, Vt = np.linalg.svd(np.asarray(A)); H = Vt[-1].reshape(3, 3)
    H = np.linalg.inv(Td) @ H @ Ts
    return H / H[2, 2]


def apply(H, p):
    v = H @ np.array([p[0], p[1], 1.0]); return (v[0] / v[2], v[1] / v[2])


def register(photo, pairs_path, out, project=None, site=None, layers=None, ppm=40.0, margin=3.0):
    pairs = json.load(open(pairs_path, encoding="utf-8"))
    if len(pairs) < 4:
        sys.exit("至少要 4 組對應點（最好是分散在照片四角的地界角點）")
    px = [p["px"] for p in pairs]; lc = [p["local"] for p in pairs]
    H = homography(px, lc)
    res = []
    for p in pairs:
        q = apply(H, p["px"]); res.append(math.dist(q, p["local"]))
    xs = [p[0] for p in lc]; ys = [p[1] for p in lc]
    x0, x1, y0, y1 = min(xs) - margin, max(xs) + margin, min(ys) - margin, max(ys) + margin
    W, Hh = int((x1 - x0) * ppm), int((y1 - y0) * ppm)
    T = np.array([[1 / ppm, 0, x0], [0, -1 / ppm, y1], [0, 0, 1]])           # 輸出像素 → 局部 m
    M = np.linalg.inv(H) @ T; M = M / M[2, 2]                                # 輸出像素 → 照片像素
    im = Image.open(photo).convert("RGB")
    rect = im.transform((W, Hh), Image.PERSPECTIVE, tuple(M.flatten()[:8]), Image.BICUBIC, fillcolor=(255, 255, 255))
    rect.save(out + "_rectified.png")
    chk = rect.copy(); d = ImageDraw.Draw(chk)
    to_px = lambda p: ((p[0] - x0) * ppm, (y1 - p[1]) * ppm)
    if site and project:
        import ezdxf
        from ezdxf import path as zpath
        sys.path.insert(0, __import__("os").path.dirname(__file__))
        from frame import load_frame
        fr = load_frame(project); want = set((layers or "A-SITE").split(","))
        for e in ezdxf.readfile(site).modelspace():
            if e.dxf.layer not in want: continue
            try:
                pts = [to_px(fr.to_local(q)) for q in zpath.make_path(e).flattening(0.02 * fr.unit)]
            except Exception:
                continue
            if len(pts) >= 2: d.line(pts, fill=(255, 0, 0), width=2)
    for p, r in zip(pairs, res):
        c = to_px(p["local"]); d.ellipse([c[0] - 6, c[1] - 6, c[0] + 6, c[1] + 6], outline=(0, 0, 255), width=2)
        d.text((c[0] + 8, c[1] - 8), "%s %.2fm" % (p.get("name", ""), r), fill=(0, 0, 255), font=_font(14))
    chk.save(out + "_check.png")
    json.dump({"H_px_to_local": H.tolist(), "residual_m": res, "pairs": pairs,
               "rectified": {"x0": x0, "y1": y1, "ppm": ppm}}, open(out + "_H.json", "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    print("對位誤差（m）：" + "，".join("%s %.2f" % (p.get("name", i), r) for i, (p, r) in enumerate(zip(pairs, res))))
    print("最大 %.2f m%s" % (max(res), "（> 0.3 m：參考點可能讀錯，先別拿來量）" if max(res) > 0.3 else ""))
    print("轉正圖 %s_rectified.png；檢查圖 %s_check.png（紅線 = 基地線，應與草圖底圖重合）" % (out, out))


def measure(hjson, pts):
    H = np.asarray(json.load(open(hjson, encoding="utf-8"))["H_px_to_local"])
    for s in pts:
        x, y = map(float, s.split(","))
        q = apply(H, (x, y)); print("px (%g, %g) → 局部 (%.2f, %.2f) m" % (x, y, q[0], q[1]))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); sub = ap.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("grid"); g.add_argument("photo"); g.add_argument("out"); g.add_argument("--step", type=int, default=100)
    r = sub.add_parser("register"); r.add_argument("photo"); r.add_argument("pairs"); r.add_argument("out")
    r.add_argument("--project"); r.add_argument("--site"); r.add_argument("--layers"); r.add_argument("--ppm", type=float, default=40.0)
    m = sub.add_parser("measure"); m.add_argument("hjson"); m.add_argument("pts", nargs="+")
    a = ap.parse_args()
    if a.cmd == "grid": grid(a.photo, a.out, a.step)
    elif a.cmd == "register": register(a.photo, a.pairs, a.out, a.project, a.site, a.layers, a.ppm)
    else: measure(a.hjson, a.pts)
