# -*- coding: utf-8 -*-
"""局部座標框架：以地界上的一點為原點、一條地界邊為 +x（單位：公尺），和 CAD 世界座標互轉。

為什麼要局部座標：基地通常不是正南北，設計時「沿地界的長度、離地界的距離」才是有意義的數字；
用局部座標寫設計值（例如「大廳西牆距東界 2 m」），輸出時再轉回 CAD 世界座標，就能直接疊在基地圖上。

  local (x, y) [m]  ──to_world──▶  world (X, Y) [CAD 單位]
  +x = 原點 → 第二點的方向；+y = +x 逆時針轉 90°（基地在 +x 右手邊時，基地內的 y 為負，這是正常的）
  unit = 每公尺幾個 CAD 單位（mm 圖 = 1000，m 圖 = 1）
"""
import json
import math


class Frame:
    def __init__(self, origin=(0.0, 0.0), angle_deg=0.0, unit=1000.0, north_deg=None):
        self.origin = (float(origin[0]), float(origin[1]))   # 世界座標（CAD 單位）
        self.angle = float(angle_deg)                         # 局部 +x 在世界座標中的方向（度）
        self.unit = float(unit)
        # 真北在局部座標中的方向（度，0 = +x）。CAD 世界座標若為正北朝上（TWD97 等），= 90 - angle
        self.north = float(north_deg) if north_deg is not None else 90.0 - self.angle
        a = math.radians(self.angle)
        self._c, self._s = math.cos(a), math.sin(a)

    # ---- 轉換
    def to_world(self, p):
        x, y = p[0] * self.unit, p[1] * self.unit
        return (self.origin[0] + x * self._c - y * self._s, self.origin[1] + x * self._s + y * self._c)

    def to_local(self, P):
        dx, dy = P[0] - self.origin[0], P[1] - self.origin[1]
        return ((dx * self._c + dy * self._s) / self.unit, (-dx * self._s + dy * self._c) / self.unit)

    def ang_to_world(self, deg_local):
        return deg_local + self.angle

    def ang_to_local(self, deg_world):
        return deg_world - self.angle

    # ---- 建立
    @classmethod
    def from_edge(cls, a_world, b_world, unit=1000.0, north_deg=None):
        """以地界邊 a→b 建框架：原點 = a，+x = a→b"""
        ang = math.degrees(math.atan2(b_world[1] - a_world[1], b_world[0] - a_world[0]))
        return cls(a_world, ang, unit, north_deg)

    # ---- 存取（project.json 的 "frame" 欄）
    def to_dict(self):
        return {"origin": list(self.origin), "angle_deg": self.angle, "unit": self.unit, "north_deg": self.north}

    @classmethod
    def from_dict(cls, d):
        return cls(d["origin"], d["angle_deg"], d.get("unit", 1000.0), d.get("north_deg"))

    def __repr__(self):
        return "Frame(origin=%s, angle=%.6f°, unit=%g, north=%.3f°)" % (self.origin, self.angle, self.unit, self.north)


def load_frame(project_json):
    with open(project_json, encoding="utf-8") as f:
        return Frame.from_dict(json.load(f)["frame"])
