#!/usr/bin/env python3
"""產生 musicsword_phone_test.toe（不用打開 TouchDesigner 手動拉節點）。

做法：拿 TouchDesigner 內建的空白專案，用 toeexpand 展開成文字檔，
加一個 bootstrap Execute DAT（專案啟動時執行 td_build.py 建出整個網路），再用 toecollapse 包回 .toe。

    py phone_app\\td\\make_toe.py
"""
from __future__ import annotations

import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

TD = Path(r"C:\Program Files\Derivative\TouchDesigner")
TEMPLATE = TD / "Samples" / "Setup" / "Base" / "NewProject.toe"
HERE = Path(__file__).resolve().parent
OUT = HERE / "musicsword_phone_test.toe"

BOOTSTRAP = """\
# 專案啟動時執行同資料夾的 td_build.py，建立／更新整個測試網路（結果寫到 td_status.txt）。
import os
import traceback


def _build():
    try:
        path = os.path.join(project.folder, 'td_build.py')
        exec(open(path, encoding='utf-8').read(), globals())
    except Exception:
        with open(os.path.join(project.folder, 'td_status.txt'), 'w', encoding='utf-8') as f:
            f.write('BUILD ERROR\\n' + traceback.format_exc())


def onStart():
    _build()
    return


def onCreate():
    _build()
    return
"""


def dat_text(text: str) -> bytes:
    """DAT 內容的展開格式：'2\\n*' + 1×1 表格標頭 + 字串長度 + 內容。"""
    body = text.encode("utf-8")
    return b"2\n*" + struct.pack(">6i", 1, 1, 1, 1, 2, len(body)) + body


def main() -> None:
    if not TEMPLATE.exists():
        sys.exit(f"找不到 TouchDesigner 範本：{TEMPLATE}")
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        toe = work / "p.toe"
        shutil.copy(TEMPLATE, toe)
        # toeexpand／toecollapse 成功時也會回傳非 0，所以改用產出的檔案判斷
        subprocess.run([str(TD / "bin" / "toeexpand.exe"), toe.name], cwd=work, capture_output=True)
        d = work / "p.toe.dir"
        if not (work / "p.toe.toc").exists():
            sys.exit("toeexpand 失敗")

        start = (d / ".start").read_text(encoding="utf-8").replace("cookrate 60", "cookrate 120")
        (d / ".start").write_text(start, encoding="utf-8", newline="\n")

        (d / "project1").mkdir(exist_ok=True)
        (d / "project1" / "bootstrap.n").write_text(
            "DAT:execute\ntile -250 200 130 90\nflags =  viewer 1 parlanguage 0\n"
            "color 0.55 0.55 0.55 \nend\n", encoding="utf-8", newline="\n")
        (d / "project1" / "bootstrap.parm").write_text(
            "?\nstart 0 on\ncreate 0 on\nlanguage 0 python\n?\n", encoding="utf-8", newline="\n")
        (d / "project1" / "bootstrap.text").write_bytes(dat_text(BOOTSTRAP))

        toc = (work / "p.toe.toc").read_text(encoding="utf-8").splitlines()
        i = toc.index("project1.panel") + 1
        toc[i:i] = ["project1/bootstrap.n", "project1/bootstrap.parm", "project1/bootstrap.text"]
        (work / "p.toe.toc").write_text("\n".join(toc) + "\n", encoding="utf-8", newline="\n")

        toe.unlink()
        r = subprocess.run([str(TD / "bin" / "toecollapse.exe"), toe.name], cwd=work, capture_output=True, text=True)
        if not toe.exists():
            sys.exit("toecollapse 失敗：" + r.stdout + r.stderr)
        shutil.copy(toe, OUT)
    print(f"已產生 {OUT}")


if __name__ == "__main__":
    main()
