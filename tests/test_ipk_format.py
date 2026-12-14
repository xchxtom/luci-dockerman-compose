#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""IPK 格式合规性测试（防止再次生成 opkg 不认的包）。

背景：OpenWrt 的 .ipk 不是 Debian 的 ar 容器，而是

    gzip( tar[ ./debian-binary, ./data.tar.gz, ./control.tar.gz ] )

早期用 ar 生成时，opkg 直接报 ``pkg_init_from_file: Malformed package file``。
本测试按 OpenWrt 官方包的实测结构逐项校验。

用法:
    python tests/test_ipk_format.py                        # 测 dist/packages 下的 ipk
    python tests/test_ipk_format.py <官方样本.ipk> ...      # 额外与官方包比对结构
"""

import glob
import gzip
import io
import os
import re
import subprocess
import sys
import tarfile
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
OUT = os.path.join(ROOT, "dist", "packages")

ok = fail = 0


def check(name, cond, detail=""):
    global ok, fail
    if cond:
        ok += 1
        print("  PASS  %s" % name)
    else:
        fail += 1
        print("  FAIL  %s   %s" % (name, detail))


def rel(name):
    return name[2:] if name.startswith("./") else name


def load(path):
    blob = open(path, "rb").read()
    raw = gzip.decompress(blob)
    outer = tarfile.open(fileobj=io.BytesIO(raw))
    members = {rel(m.name): outer.extractfile(m).read()
               for m in outer.getmembers() if m.isfile()}
    return blob, raw, outer, members


def test_ipk(path):
    print("\n== %s ==" % os.path.basename(path))
    blob, raw, outer, members = load(path)

    # --- 封装层
    check("外层是 gzip（非 ar）", blob[:2] == b"\x1f\x8b", blob[:4])
    check("外层 gzip 头为 gzip -n 风格（mtime=0, OS=Unix）",
          blob[:10] == b"\x1f\x8b\x08\x00\x00\x00\x00\x00\x00\x03", blob[:10].hex())
    order = [rel(m.name) for m in outer.getmembers()]
    check("外层成员顺序 debian-binary/data.tar.gz/control.tar.gz",
          order == ["debian-binary", "data.tar.gz", "control.tar.gz"], order)
    check("外层 tar 为 GNU 格式（ustar  \\0）", raw[257:265] == b"ustar  \x00", raw[257:265])
    check("debian-binary 内容为 2.0\\n", members.get("debian-binary") == b"2.0\n")

    # --- control.tar.gz
    check("内层 control.tar.gz 是 gzip", members["control.tar.gz"][:2] == b"\x1f\x8b")
    ctrl = tarfile.open(fileobj=io.BytesIO(members["control.tar.gz"]), mode="r:gz")
    cnames = [rel(n) for n in ctrl.getnames()]
    for need in ("control", "postinst", "prerm"):
        check("control.tar.gz 含 %s" % need, need in cnames, cnames)
    control = ctrl.extractfile("./control").read().decode()

    for field in ("Package", "Version", "Depends", "Architecture", "Description"):
        check("control 有 %s 字段" % field,
              re.search(r"(?m)^%s:" % field, control) is not None)
    check("Architecture: all", "Architecture: all" in control)
    check("control 以单个换行结尾", control.endswith("\n") and not control.endswith("\n\n"))
    m = re.search(r"(?m)^Installed-Size:\s*(\d+)\s*$", control)
    check("Installed-Size 为数字", m is not None)

    # --- 安装脚本
    tmp = tempfile.mkdtemp()
    for name in ("postinst", "prerm"):
        body = ctrl.extractfile("./" + name).read()
        check("%s 以 #!/bin/sh 开头" % name, body.startswith(b"#!/bin/sh"))
        p = os.path.join(tmp, name)
        open(p, "wb").write(body)
        r = subprocess.run(["sh", "-n", p], capture_output=True, text=True)
        check("%s 语法正确" % name, r.returncode == 0, r.stderr.strip()[:100])

    # --- data.tar.gz
    check("内层 data.tar.gz 是 gzip", members["data.tar.gz"][:2] == b"\x1f\x8b")
    data = tarfile.open(fileobj=io.BytesIO(members["data.tar.gz"]), mode="r:gz")
    ms = data.getmembers()
    bad = [x.name for x in ms
           if x.name not in (".", "./")
           and (not x.name.startswith("./") or ".." in x.name.split("/"))]
    check("data 内路径均为相对且不含 ..", not bad, bad[:5])
    check("data 首项是根目录", ms[0].name in (".", "./") and ms[0].isdir(), ms[0].name)
    files = [x for x in ms if x.isfile()]
    check("data 至少 40 个文件", len(files) >= 40, len(files))
    check("所有文件属主 uid/gid = 0",
          all(x.uid == 0 and x.gid == 0 for x in ms))
    check("目录权限 0755",
          all(x.mode == 0o755 for x in ms if x.isdir()))
    check("文件权限仅 0644/0755",
          all(x.mode in (0o644, 0o755) for x in files),
          sorted({oct(x.mode) for x in files}))
    exe = [x.name for x in files if x.mode & 0o111]
    check("可执行文件只有 3 个（init.d / uci-defaults / compose-job.sh）",
          len(exe) == 3 and all(
              n.endswith(("init.d/dockerman", "uci-defaults/luci-app-dockerman",
                          "compose-job.sh")) for n in exe), exe)

    # --- 关键文件确实在包里
    names = {rel(x.name) for x in files}
    for need in ("etc/init.d/dockerman",
                 "etc/uci-defaults/luci-app-dockerman",
                 "usr/lib/lua/luci/controller/dockerman.lua",
                 "usr/lib/lua/luci/model/dockerman/compose.lua",
                 "usr/lib/lua/luci/view/dockerman/compose.htm",
                 "www/luci-static/resources/dockerman/compose.js",
                 "www/luci-static/resources/dockerman/compose.css",
                 "usr/libexec/dockerman/compose-job.sh",
                 "usr/share/rpcd/acl.d/luci-app-dockerman.json"):
        check("包含 %s" % need, need in names)

    return {"control": control, "names": names, "count": len(files)}


def compare_official(official_path, mine):
    print("\n== 与官方包结构比对：%s ==" % os.path.basename(official_path))
    blob, raw, outer, members = load(official_path)
    check("官方包同样是 gzip 封装", blob[:2] == b"\x1f\x8b")
    check("官方包外层 gzip 头一致",
          blob[:10] == b"\x1f\x8b\x08\x00\x00\x00\x00\x00\x00\x03", blob[:10].hex())
    check("官方包外层成员顺序一致",
          [rel(m.name) for m in outer.getmembers()] ==
          ["debian-binary", "data.tar.gz", "control.tar.gz"])
    check("官方包外层 tar 同为 GNU 格式", raw[257:265] == b"ustar  \x00")

    oc = tarfile.open(fileobj=io.BytesIO(members["control.tar.gz"]), mode="r:gz")
    check("官方 control.tar.gz 同样含 ./control",
          "control" in [rel(n) for n in oc.getnames()])
    od = tarfile.open(fileobj=io.BytesIO(members["data.tar.gz"]), mode="r:gz")
    check("官方 data 首项同为根目录 .", rel(od.getmembers()[0].name) == "")
    check("官方 data 内路径同样以 ./ 开头",
          all(x.name.startswith("./") for x in od.getmembers()))
    check("官方包文件属主同样 uid/gid=0",
          all(x.uid == 0 and x.gid == 0 for x in od.getmembers()))
    print("  （官方 %d 个文件，本包 %d 个）" % (
        len([x for x in od.getmembers() if x.isfile()]), mine["count"]))


def main():
    targets = [a for a in sys.argv[1:] if not a.startswith("-")]
    official = [t for t in targets if "official" in os.path.basename(t).lower()]
    extra = [t for t in targets if t not in official]

    ipks = extra or sorted(glob.glob(os.path.join(OUT, "*.ipk")))
    if not ipks:
        raise SystemExit("没有找到 ipk，先运行 python tools/build_packages.py")

    res = None
    for p in ipks:
        res = test_ipk(p)
    for o in official:
        if res:
            compare_official(o, res)

    print("\n结果: %d 通过, %d 失败" % (ok, fail))
    sys.exit(1 if fail else 0)


if __name__ == "__main__":
    main()
