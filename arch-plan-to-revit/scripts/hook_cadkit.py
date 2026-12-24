# -*- coding: utf-8 -*-
"""從 arch-sketch-to-plan 的平面 generator 直接擷取幾何（不寫 DXF），餵進 modelkit.Model。
為什麼不讀 DXF：generator 裡就有牆中心線、厚度、開口寬，從圖上的線反推會有誤差、也分不出牆的種類。

    import hook_cadkit as H
    with H.Hook(m, gen_dir=r"...\\plan_work") as h:         # gen_dir 放進 sys.path，之後 import generator
        import generator as G
        for storey, fn in G.FLOORS.items():
            h.run(storey, lambda d, fn=fn: fn(d, 2), frame=G.F)
            # 錯層單元：with h.at(zb=2.6, zt=5.2): 單元上層的繪圖函式(d)

擷取：walls（牆段＋開口，之後呼叫 door() 的是門、window() 的是窗）、column、void_x（本層樓板挑空）、void_above（上一層樓板挑空）、
stair／flight（只有平面方向與級數）、elevator（井道：每層樓板都扣）、圖層 A-RAIL 的折線（水平欄杆）。
窗預設不挖洞（使用者通常之後才設計立面）；windows=True 才會把窗也當開口帶進來。
樓板外框圖上沒有單一圖元 → 仍由 build_model.py 用 m.slab() 給。樓梯高程圖上也沒有 → h.flights 只列出來，由 build_model.py 指定 z0、rise。
"""
import contextlib
import math
import os
import sys

SKILL = os.path.join(os.path.expanduser("~"), ".claude", "skills", "arch-sketch-to-plan", "scripts")


class Hook:
    def __init__(self, model, gen_dir=None, windows=False, rail_layers=("A-RAIL",), rail_style="bar"):
        self.m, self.windows, self.rail_layers, self.rail_style = model, windows, rail_layers, rail_style
        for p in (SKILL, gen_dir):
            if p and p not in sys.path:
                sys.path.insert(0, p)
        self.storey, self.span, self.flights, self.lifts, self._ops = None, None, [], [], []
        self._depth = 0

    def __enter__(self):
        import cadkit
        self.ck, D = cadkit, cadkit.Drawer
        self._orig = dict((k, getattr(D, k)) for k in ("walls", "door", "window", "column", "void_x", "void_above", "stair", "flight", "elevator", "pl"))
        H, O = self, self._orig

        def loc(d, p):                                               # Placed（單元旋轉、平移）→ 最外層局部座標
            while hasattr(d, "parent"):
                p, d = d.T(p), d.parent
            return (float(p[0]), float(p[1]))

        def vec(d, v):
            while hasattr(d, "parent"):
                v, d = d.V(v), d.parent
            return v

        def quiet(name, d, *a, **k):                                 # 內部互相呼叫（例如 stair 畫欄杆線）不要重複記
            H._depth += 1
            try:
                return O[name](d, *a, **k)
            finally:
                H._depth -= 1

        def walls(d, segs, openings=(), *a, **k):
            base = len(d.wall_segs)
            r = quiet("walls", d, segs, openings, *a, **k)
            zb, zt = H._z()
            for s in d.wall_segs[base:]:
                H.m.wall(loc(d, s[0]), loc(d, s[1]), s[2], zb=zb, zt=zt, kind="rc" if s[3] in ("rc", "ext") else s[3])
            for si, s, w in openings:
                (x0, y0), (x1, y1) = d.wall_segs[base + si][:2]
                L = math.hypot(x1 - x0, y1 - y0)
                H._ops.append({"key": (id(d), base + si, round(s, 3)), "c": loc(d, (x0 + (x1 - x0) * s / L, y0 + (y1 - y0) * s / L)), "w": w, "zb": zb, "kind": "opening"})
            return r

        def mark(kind, name):
            def f(d, si, s, w, *a, **k):
                for o in H._ops:
                    if o["key"] == (id(d), si, round(s, 3)):
                        o["kind"] = kind
                return quiet(name, d, si, s, w, *a, **k)
            return f

        def column(d, c, w, dd=None, rot=0.0, r=None):
            if H._depth == 0:
                zb, zt = H._z()
                ww, hh = (2 * r, 2 * r) if r else (w, dd or w)
                e = vec(d, (math.cos(math.radians(rot)), math.sin(math.radians(rot))))
                if abs(e[0]) < 0.5:
                    ww, hh = hh, ww                                   # 轉 90° → 寬深對調；斜柱請手動處理
                H.m.column(loc(d, c), ww, hh, zb=zb, zt=zt)
            return quiet("column", d, c, w, dd, rot, r)

        def void_x(d, pts):
            H.m.void(H._z()[0], [loc(d, p) for p in pts])
            return quiet("void_x", d, pts)

        def void_above(d, pts):
            H.m.void(H._z()[1], [loc(d, p) for p in pts])
            return quiet("void_above", d, pts)

        def stair(name):
            def f(d, start, direction, *a, **k):
                if H._depth == 0:
                    v = vec(d, (math.cos(math.radians(direction)), math.sin(math.radians(direction))))
                    b = dict(zip(("width", "risers", "tread") if name == "stair" else ("risers", "tread", "width"), a), **k)      # 位置或具名參數都可以
                    risers, tread, width = b["risers"], b["tread"], b["width"]
                    H.flights.append({"storey": H.storey, "zb": H._z()[0], "start": loc(d, start), "dir": v, "risers": risers, "tread": tread, "width": width})
                return quiet(name, d, start, direction, *a, **k)
            return f

        def elevator(d, inner, *a, **k):
            x0, y0, x1, y1 = inner
            q = [loc(d, p) for p in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))]
            H.lifts.append((H._z()[0], q))
            return quiet("elevator", d, inner, *a, **k)

        def pl(d, pts, layer, closed=False, **kw):
            if H._depth == 0 and layer in H.rail_layers and len(pts) >= 2:
                q = [loc(d, p) for p in pts]
                H.m.rail(q + ([q[0]] if closed else []), H._z()[0], H.rail_style)
            return O["pl"](d, pts, layer, closed=closed, **kw)

        D.walls, D.door, D.window, D.column = walls, mark("door", "door"), mark("window", "window"), column
        D.void_x, D.void_above, D.stair, D.flight, D.elevator, D.pl = void_x, void_above, stair("stair"), stair("flight"), elevator, pl
        return self

    def __exit__(self, *exc):
        for k, f in self._orig.items():
            setattr(self.ck.Drawer, k, f)
        for o in self._ops:
            if o["kind"] != "window" or self.windows:
                self.m.door(o["c"], o["w"], zb=o["zb"], kind=o["kind"])
        lo = min([z for z, _ in self.lifts] or [0])
        for z, q in self.lifts:                                      # 電梯井：最底層留機坑板，其他層扣洞
            if z > lo + 1e-6:
                self.m.void(z, q)
        return False

    def _z(self):
        return self.span or self.m._span(self.storey, None, None)

    @contextlib.contextmanager
    def at(self, zb, zt):
        old, self.span = self.span, (zb, zt)
        try:
            yield
        finally:
            self.span = old

    def run(self, storey, draw, frame, scale=100, zt=None):
        """storey：project.json levels 的名稱；draw(d)：把那一層畫進 Drawer 的函式"""
        self.storey = storey
        self.span = (self.m.z(storey), zt) if zt is not None else None
        d = self.ck.Drawer(self.ck.new_doc(frame, scale), frame, scale, floor=storey)
        draw(d)
        self.span = None
        return d
