# -*- coding: utf-8 -*-
"""在專案裡建工作區：python -B -X utf8 init_project.py "專案資料夾/revit_work"
複製 Revit、立面、剖面三個 skill 的程式與範本。已有的 project.json、build_model.py、window_spec.py、model_log.md 不覆蓋（那是專案資料）；
程式檔有改過的（專案專屬的調整）也不覆蓋，只列出來。
"""
import filecmp
import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SKILLS = os.path.dirname(os.path.dirname(HERE))
dst = os.path.abspath(sys.argv[1])
os.makedirs(dst, exist_ok=True)
for skill in ("arch-plan-to-revit", "arch-elevation", "arch-section"):
    root = os.path.join(SKILLS, skill)
    if not os.path.isdir(root):
        print("! 沒有安裝 %s → 這部分略過" % skill)
        continue
    for sub in ("scripts", "templates"):
        if not os.path.isdir(os.path.join(root, sub)):
            continue
        for f in sorted(os.listdir(os.path.join(root, sub))):
            a, b = os.path.join(root, sub, f), os.path.join(dst, f)
            if not os.path.isfile(a) or f == "init_project.py":
                continue
            if not os.path.exists(b):
                shutil.copyfile(a, b)
                print("+", f)
            elif not filecmp.cmp(a, b, False):
                print("= 保留專案裡的", f)
