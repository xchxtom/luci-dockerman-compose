#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 luci-app-dockerman 源码树中的文本文件统一规范为 LF 换行。

背景：Linux 下的 /bin/sh、Lua 模板编译器都不接受 CRLF。
  - 脚本含 CRLF 时，shebang 变成 "#!/bin/sh\\r"，内核按字面去找解释器
    "/bin/sh\\r"，报 `: not found`；`. /lib/functions.sh\\r` 报
    `can't open '/lib/functions.sh\\n'`（错误信息里那个换行就是 \\r 被显示）。
  - .htm 模板含 CRLF 时，LuCI 编译模板会报
    `Syntax error: unfinished string near '"'`。

用法：
    python tools/normalize_eol.py            # 修正并报告
    python tools/normalize_eol.py --check    # 只检查，有 CRLF 时退出码 1
"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
APP = os.path.join(ROOT, "applications", "luci-app-dockerman")
# dist 下的 shell 脚本同样需要 LF
EXTRA_DIRS = [os.path.join(ROOT, "dist"), os.path.join(ROOT, "tools"), HERE]

# 视为文本的后缀（其它一律当二进制跳过）
TEXT_EXT = {
    ".sh", ".lua", ".htm", ".html", ".js", ".css", ".json", ".md",
    ".txt", ".conf", ".uci", ".py", ".init", ".in", ".lst", ".yml", ".yaml",
}
# root/ 下这些无扩展名的文件也是脚本
NOEXT_SCRIPTS = {"luci-app-dockerman", "dockerman", "dockerman-compose"}


def is_text(path, data):
    if b"\x00" in data:
        return False
    ext = os.path.splitext(path)[1].lower()
    if ext in TEXT_EXT:
        return True
    if not ext:
        base = os.path.basename(path)
        if base in NOEXT_SCRIPTS:
            return True
        # 首行是 shebang 也当脚本
        if data.startswith(b"#!"):
            return True
    return False


def iter_files():
    for base in [APP] + EXTRA_DIRS:
        if not os.path.isdir(base):
            continue
        for dirpath, dirnames, filenames in os.walk(base):
            dirnames[:] = sorted(d for d in dirnames
                                 if d not in {".git", "__pycache__", "node_modules", "packages"})
            for fn in sorted(filenames):
                yield os.path.join(dirpath, fn)


def main():
    check_only = "--check" in sys.argv
    bad, fixed = [], []
    for full in iter_files():
        try:
            with open(full, "rb") as f:
                data = f.read()
        except OSError:
            continue
        if b"\r" not in data or not is_text(full, data):
            continue
        rel = os.path.relpath(full, ROOT).replace(os.sep, "/")
        bad.append((rel, data.count(b"\r\n")))
        if not check_only:
            with open(full, "wb") as f:
                f.write(data.replace(b"\r\n", b"\n").replace(b"\r", b"\n"))
            fixed.append(rel)

    if not bad:
        print("OK：未发现 CRLF 文本文件")
        return 0
    for rel, n in bad:
        print("%s %-72s CRLF=%d" % ("FIX " if not check_only else "BAD ", rel, n))
    print("\n%s %d 个文件" % ("已修正" if not check_only else "需修正", len(bad)))
    return 1 if check_only else 0


if __name__ == "__main__":
    sys.exit(main())
