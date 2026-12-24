# -*- coding: utf-8 -*-
"""DWG → DXF（用 AutoCAD 內建的 accoreconsole，不開視窗）：python dwg2dxf.py in.dwg [out.dxf]

ezdxf 讀不了 DWG；使用者在 AutoCAD 存的多半是 DWG，先轉成 DXF 再處理。
找不到 AutoCAD 時請使用者在 AutoCAD 另存 DXF（檔案 > 另存新檔 > AutoCAD 2018 DXF）。
"""
import glob
import os
import subprocess
import sys
import tempfile


def find_accore():
    c = sorted(glob.glob(r"C:\Program Files\Autodesk\AutoCAD *\accoreconsole.exe"))
    return c[-1] if c else None


def dwg2dxf(src, dst=None, timeout=180):
    exe = find_accore()
    if not exe:
        raise FileNotFoundError("找不到 accoreconsole.exe（AutoCAD）")
    dst = os.path.abspath(dst or os.path.splitext(src)[0] + ".dxf")
    # accoreconsole 對非 ASCII 路徑不穩：先複製到暫存的英文路徑
    tmp = tempfile.mkdtemp(prefix="dwg2dxf_")
    s_in, s_out = os.path.join(tmp, "in.dwg"), os.path.join(tmp, "out.dxf")
    with open(src, "rb") as fi, open(s_in, "wb") as fo:
        fo.write(fi.read())
    scr = os.path.join(tmp, "go.scr")
    with open(scr, "w", encoding="utf-8") as f:
        f.write('FILEDIA 0\n_.DXFOUT "%s" 16\n_.QUIT _Y\n' % s_out)
    subprocess.run([exe, "/i", s_in, "/s", scr], capture_output=True, timeout=timeout)
    if not os.path.exists(s_out):
        raise RuntimeError("轉檔失敗（accoreconsole 沒產生 DXF）")
    with open(s_out, "rb") as fi, open(dst, "wb") as fo:
        fo.write(fi.read())
    return dst


if __name__ == "__main__":
    print(dwg2dxf(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else None))
