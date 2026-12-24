# -*- coding: utf-8 -*-
"""專案設定（project.json）與「輸出紀錄」：防止蓋掉使用者在 AutoCAD 改過的檔案。

每次程式寫出 DXF／PDF／PNG 都用 record()／safe_save_dxf() 記下大小與雜湊。下次要寫同一個檔之前，
若檔案已經跟紀錄不同（使用者用 AutoCAD 存過、或 AutoCAD 產生了 .bak），就拒絕覆蓋並提示先比對差異。

命令列：
  python project.py check  <project.json>            列出被別人改過的輸出檔
  python project.py record <project.json> <file>...  把目前檔案狀態記為「我產生的版本」（確認合併後才用）
"""
import hashlib
import json
import os
import sys


class UserEditedError(RuntimeError):
    pass


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def save(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def _sig(path):
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return {"size": os.path.getsize(path), "sha1": h.hexdigest()}


def _key(proj_path, file_path):
    base = os.path.dirname(os.path.abspath(proj_path))
    try:
        return os.path.relpath(os.path.abspath(file_path), base)
    except ValueError:
        return os.path.abspath(file_path)


def record(proj_path, *files):
    d = load(proj_path)
    rec = d.setdefault("outputs", {})
    for f in files:
        if os.path.exists(f):
            rec[_key(proj_path, f)] = _sig(f)
    save(proj_path, d)


def edited_by_others(proj_path, file_path):
    """True = 檔案存在、但不是我們上次寫出的版本（或從沒紀錄過）"""
    if not os.path.exists(file_path):
        return False
    rec = load(proj_path).get("outputs", {}).get(_key(proj_path, file_path))
    if rec is None:
        return True
    return _sig(file_path) != rec


def safe_save_dxf(doc, path, proj_path, force=False):
    """寫 DXF 前檢查；被改過就丟 UserEditedError（除非使用者明確同意覆蓋 → force=True）"""
    if not force and edited_by_others(proj_path, path):
        raise UserEditedError(
            "%s 跟上次程式輸出的版本不同（可能是你在 AutoCAD 改過）。先用 diff_dxf.py 比對，"
            "把修改併進來，或在確認後用 force=True 覆蓋。" % path)
    doc.saveas(path)
    record(proj_path, path)


def check(proj_path):
    d = load(proj_path)
    base = os.path.dirname(os.path.abspath(proj_path))
    bad = []
    for k in d.get("outputs", {}):
        p = k if os.path.isabs(k) else os.path.join(base, k)
        if os.path.exists(p) and edited_by_others(proj_path, p):
            bad.append(p)
    return bad


if __name__ == "__main__":
    cmd, proj = sys.argv[1], sys.argv[2]
    if cmd == "check":
        bad = check(proj)
        print("沒有被改過的輸出檔" if not bad else "以下檔案和上次輸出不同（可能被你改過）：\n  " + "\n  ".join(bad))
    elif cmd == "record":
        record(proj, *sys.argv[3:])
        print("已記錄 %d 個檔案" % len(sys.argv[3:]))
