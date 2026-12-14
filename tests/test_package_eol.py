#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""回归测试：安装包内不得出现 CRLF 换行。

历史问题（2026.11.18-r1 用户实测）：
  opkg install 报
    /etc/uci-defaults/luci-app-dockerman: line 2: : not found
    .: can't open '/lib/functions.sh\\n': No such file or directory
    /bin/sh: can't open '/etc/rc.common\\n'
  原因是脚本存成了 CRLF：shebang 变成 "#!/bin/sh\\r"，". /lib/functions.sh\\r"
  被 sh 当成带 \\r 的文件名。
  同时 LuCI 编译 apply_widget.htm 报
    Syntax error ... :1: unfinished string near '"'
  同样是 CRLF 让模板生成的 Lua 字符串断裂。

本测试同时校验源码树与两个安装包的产物。
"""

import io
import os
import subprocess
import sys
import tarfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
APP = os.path.join(ROOT, "applications", "luci-app-dockerman")
PKGDIR = os.path.join(ROOT, "dist", "packages")

sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, HERE)

ok = fail = 0


def check(cond, label, extra=""):
    global ok, fail
    if cond:
        ok += 1
        print("  PASS  " + label)
    else:
        fail += 1
        print("  FAIL  " + label + (("  -> " + extra) if extra else ""))


# ---------------------------------------------------------------- 1. 源码树

print("== 源码树文本文件换行 ==")
r = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "normalize_eol.py"), "--check"],
                   capture_output=True, text=True, cwd=ROOT)
check(r.returncode == 0, "源码树无 CRLF 文本文件",
      (r.stdout or "").strip().splitlines()[-1] if r.stdout else "")

print("== 关键脚本首行 ==")
for rel in ["root/etc/uci-defaults/luci-app-dockerman",
            "root/etc/init.d/dockerman",
            "root/usr/libexec/dockerman/compose-job.sh"]:
    p = os.path.join(APP, rel)
    data = open(p, "rb").read()
    check(b"\r" not in data, "%s 无 CR" % rel)
    # init.d 脚本首行可能是 "#!/bin/sh /etc/rc.common"，因此只要求以 #!/bin/sh 开头
    first = data.split(b"\n", 1)[0]
    check(first in (b"#!/bin/sh", b"#!/bin/sh /etc/rc.common"), "%s shebang 正确" % rel,
          repr(first))


# ---------------------------------------------------------------- 2. IPK

def newest(suffix):
    if not os.path.isdir(PKGDIR):
        return None
    cand = sorted(f for f in os.listdir(PKGDIR) if f.endswith(suffix))
    return os.path.join(PKGDIR, cand[-1]) if cand else None


print("== IPK 包内换行 ==")
ipk = newest(".ipk")
check(ipk is not None, "找到 .ipk 产物")
if ipk:
    blob = open(ipk, "rb").read()
    outer = tarfile.open(fileobj=io.BytesIO(blob), mode="r:gz")
    m = {(n.name[2:] if n.name.startswith("./") else n.name): outer.extractfile(n).read()
         for n in outer.getmembers() if n.isfile()}
    ctrl = tarfile.open(fileobj=io.BytesIO(m["control.tar.gz"]), mode="r:gz")
    data = tarfile.open(fileobj=io.BytesIO(m["data.tar.gz"]), mode="r:gz")

    for name in ("postinst", "prerm"):
        s = ctrl.extractfile("./" + name).read()
        check(b"\r" not in s, "control.tar.gz:%s 无 CRLF" % name)
        check(s.startswith(b"#!/bin/sh\n"), "%s shebang 正确" % name, repr(s[:16]))
    check(b"\r" not in ctrl.extractfile("./control").read(), "control 无 CRLF")

    TEXT = (".sh", ".lua", ".htm", ".html", ".js", ".css", ".json")
    bad = []
    for mem in data.getmembers():
        if not mem.isfile():
            continue
        nm = mem.name[2:] if mem.name.startswith("./") else mem.name
        if not nm.endswith(TEXT):
            continue
        body = data.extractfile(mem).read()
        if b"\r" in body:
            bad.append((nm, body.count(b"\r\n")))
    check(not bad, "data.tar.gz 全部脚本文本为 LF", str(bad[:4]))

    ucd = data.extractfile("./etc/uci-defaults/luci-app-dockerman").read()
    check(ucd.startswith(b"#!/bin/sh\n"), "uci-defaults shebang 正确", repr(ucd[:16]))
    check(b". $IPKG_INSTROOT/lib/functions.sh\n" in ucd, "uci-defaults 的 source 行完整")

    aw = data.extractfile("./usr/lib/lua/luci/view/dockerman/apply_widget.htm").read()
    check(b"\r" not in aw, "apply_widget.htm 无 CRLF（否则模板报 unfinished string）")


# ---------------------------------------------------------------- 3. APK

print("== APK 包内换行 ==")
apk = newest(".apk")
check(apk is not None, "找到 .apk 产物")
if apk:
    import adbpkg
    pkg = adbpkg.ApkPackage(open(apk, "rb").read())
    scripts = pkg.meta.get("scripts") or {}
    for k, v in scripts.items():
        if isinstance(v, (bytes, bytearray)):
            check(b"\r" not in bytes(v), "scripts.%s 无 CRLF" % k)
    bad = []
    for pidx, fidx, body in pkg.data_blocks:
        d = pkg.paths[pidx - 1]
        dn = (d.get("name") or b"").decode()
        fo = (d.get("files") or {}).get("_items")[fidx - 1]
        nm = (dn + "/" + (fo.get("name") or b"").decode()).lstrip("/")
        if nm.endswith((".sh", ".lua", ".htm", ".html", ".js", ".css", ".json")) and b"\r" in body:
            bad.append(nm)
    check(not bad, "APK DATA 块脚本文本为 LF", str(bad[:4]))

print("\n结果: %d 通过, %d 失败" % (ok, fail))
sys.exit(1 if fail else 0)
