# -*- coding: utf-8 -*-
"""開窗設計 → windows.json（立面圖和 Revit 共用同一份，圖和模型才不會對不上）。
    from winkit import Windows
    W = Windows(levels)                                     # {"1F": 0.0, "2F": 4.2, …}
    W.type("雙開窗", h=1.20, sill=0.70, nv=2)                # 種類：高、窗台（從 FL 起算）、直向幾格、橫框高度（從 FL）
    W.type("落地窗", h=2.60, sill=0.0, nv=3, hs=[0.80])
    W.put("S", "雙開窗", 4.60, 6.30, ["2F", "3F"])           # 面、種類、沿牆範圍（世界座標：S/N 用 x，W/E 用 y）、樓層
    W.put("S", "落地窗", 0.10, 3.90, ["2F"], h=5.1, hs=[0.8, 2.6])      # 單扇例外：直接改參數
    W.mirror("W", 14.0, src=lambda w: w["a"] < 14)          # 以 y = 14 為軸，鏡射複製同一面
    W.save("windows.json")
"""
import json


class Windows:
    def __init__(self, levels):
        self.lv, self.types, self.out = levels, {}, []

    def type(self, name, h, sill=0.0, nv=1, hs=(), kind="window", shade=True):
        self.types[name] = dict(h=h, sill=sill, nv=nv, hs=list(hs), kind=kind, shade=shade)

    def put(self, side, name, a, b, floors, ray0=None, vs=None, **over):
        """vs：直框位置（世界座標）；不給就照 nv 等分。floors 可放樓層名或高程"""
        assert side in "SNWE" and b > a, (side, a, b)
        t = dict(self.types[name], **over)
        for f in floors if isinstance(floors, (list, tuple)) else [floors]:
            fl = self.lv[f] if isinstance(f, str) else float(f)
            v = vs if vs is not None else [a + (b - a) * k / t["nv"] for k in range(1, t["nv"])]
            self.out.append({"side": side, "name": name, "kind": t["kind"], "a": round(a, 4), "b": round(b, 4), "z0": round(fl + t["sill"], 4),
                             "z1": round(fl + t["sill"] + t["h"], 4), "vs": [round(x, 4) for x in v], "hs": [round(fl + h, 4) for h in t["hs"]],
                             "shade": t["shade"], "ray0": ray0})

    def mirror(self, side, axis, src=lambda w: True):
        for w in [w for w in self.out if w["side"] == side and src(w)]:
            m = lambda x: round(2 * axis - x, 4)
            self.out.append(dict(w, a=m(w["b"]), b=m(w["a"]), vs=sorted(m(v) for v in w["vs"])))

    def check(self):
        """同一面重疊、尺寸怪、同名但尺寸不同（通則改一扇漏一扇的常見原因）"""
        msg, size = [], {}
        for i, w in enumerate(self.out):
            if w["b"] - w["a"] < 0.4 or w["z1"] - w["z0"] < 0.4:
                msg.append("太小：%s %s" % (w["side"], w["name"]))
            if [v for v in w["vs"] if not w["a"] < v < w["b"]] or [h for h in w["hs"] if not w["z0"] < h < w["z1"]]:
                msg.append("分割線在窗外：%s %s a=%.2f z=%.2f" % (w["side"], w["name"], w["a"], w["z0"]))
            size.setdefault(w["name"], {}).setdefault("%.2f × %.2f" % (w["b"] - w["a"], w["z1"] - w["z0"]), []).append(w["side"])
            for v in self.out[:i]:
                if v["side"] == w["side"] and v["ray0"] == w["ray0"] and min(v["b"], w["b"]) - max(v["a"], w["a"]) > 0.01 and min(v["z1"], w["z1"]) - max(v["z0"], w["z0"]) > 0.01:
                    msg.append("重疊：%s %s 和 %s（a %.2f z %.2f）" % (w["side"], v["name"], w["name"], w["a"], w["z0"]))
        for n, s in size.items():
            print("  %-8s %s" % (n, "；".join("%s ×%d（%s）" % (k, len(v), "".join(sorted(set(v)))) for k, v in s.items())))
        for m in msg:
            print("  !", m)
        return msg

    def save(self, path="windows.json"):
        n = {}
        for w in self.out:
            w["i"] = n[w["side"]] = n.get(w["side"], 0) + 1
        self.check()
        json.dump(self.out, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=0)
        print("saved", path, n)
