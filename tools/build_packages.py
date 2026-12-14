#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""为 luci-app-dockerman（含 Compose 编排）生成 OpenWrt 安装包。

产出：
    dist/packages/luci-app-dockerman_<ver>_all.ipk      opkg（21.02 ~ 24.10）
    dist/packages/luci-app-dockerman-<ver>.apk          apk（24.10+ / 25.x / snapshot）

用法：
    python tools/build_packages.py                # 默认版本 = 构建日期
    python tools/build_packages.py --version 1.0  # 指定版本
"""

import gzip
import hashlib
import io
import os
import struct
import sys
import tarfile
import time
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
APP = os.path.join(ROOT, "applications", "luci-app-dockerman")
OUT = os.path.join(ROOT, "dist", "packages")
sys.path.insert(0, HERE)
import adbpkg  # noqa: E402

PKG_NAME = "luci-app-dockerman"
# 注意：描述必须是**单行**。
# apk-tools 3.x 会把描述原样写进 /lib/apk/db/installed，多行描述写进去之后
# 它自己的 v2 解析器读不回来，直接报 `v2 database format error`，
# 结果是整台机器的 apk 数据库不可用（apk list / opkg 全都失效）。
PKG_DESC = ("LuCI Support for docker (with Compose orchestration) - "
            "在原版 luci-app-dockerman 基础上增加 Docker Compose 编排界面："
            "新建或上传 compose 脚本、选择保存位置，并对已有项目执行构建、启动、停止、"
            "重启、清理、删除和查看日志（仿飞牛 fnOS 体验）。")
PKG_DEPS = ["luci-compat", "luci-lib-jsonc", "luci-lib-ip", "docker", "dockerd", "ttyd"]
PKG_LICENSE = "AGPL-3.0"
PKG_ORIGIN = "feeds/luci/applications/luci-app-dockerman"
PKG_MAINTAINER = "lisaac <lisaac.cn@gmail.com>"
PKG_URL = "https://github.com/lisaac/luci-app-dockerman"

POSTINST = """#!/bin/sh
# 安装/升级后：调用 OpenWrt 标准 default_postinst（执行 uci-defaults、处理 conffiles），
# 然后清理 LuCI 缓存并让 rpcd 重新加载 ACL
[ "${IPKG_NO_SCRIPT}" = "1" ] && exit 0
[ -s ${IPKG_INSTROOT}/lib/functions.sh ] || exit 0
. ${IPKG_INSTROOT}/lib/functions.sh
export root="${IPKG_INSTROOT}"
export pkgname="luci-app-dockerman"
default_postinst
[ -n "${IPKG_INSTROOT}" ] || {
	rm -f /tmp/luci-indexcache.*
	rm -rf /tmp/luci-modulecache/
	/etc/init.d/rpcd reload 2>/dev/null
	exit 0
}
"""

PRERM = """#!/bin/sh
# 卸载前：调用 OpenWrt 标准 default_prerm
[ -s ${IPKG_INSTROOT}/lib/functions.sh ] || exit 0
. ${IPKG_INSTROOT}/lib/functions.sh
export root="${IPKG_INSTROOT}"
export pkgname="luci-app-dockerman"
default_prerm
rm -rf /var/run/dockerman-compose 2>/dev/null
"""

# 维护脚本同样必须 LF，否则 opkg 执行时报 ": not found"
POSTINST = POSTINST.replace("\r\n", "\n")
PRERM = PRERM.replace("\r\n", "\n")


# --------------------------------------------------------------- 打包文件清单

# 源码目录 -> 安装路径前缀（对齐 luci.mk 的规则）
MAP_DIRS = [
    ("luasrc", "usr/lib/lua/luci"),
    ("htdocs", "www"),
    ("root", ""),
]
# 源码目录里不参与打包的东西
SKIP_TOP = {"Makefile", "depends.lst", "postinst", "README-compose.md", "po"}
EXEC_SUFFIX = ("/etc/init.d/", "/etc/uci-defaults/", "/etc/hotplug.d/", "/usr/libexec/")

# 需要强制 LF 的文本后缀。CRLF 会导致：
#   /bin/sh   -> shebang 变 "#!/bin/sh\r"，报 `: not found`；
#                `. /lib/functions.sh\r` 报 can't open '/lib/functions.sh\n'
#   Lua 模板  -> LuCI 编译 .htm 时报 Syntax error: unfinished string
TEXT_EXT = {
    ".sh", ".lua", ".htm", ".html", ".js", ".css", ".json", ".md",
    ".txt", ".conf", ".uci", ".init", ".in", ".lst", ".yml", ".yaml",
}
CRLF_FIXED = []


def to_lf(data, dest):
    """把文本内容的 CRLF 统一成 LF（二进制文件原样返回）。"""
    if b"\x00" in data or b"\r" not in data:
        return data
    ext = os.path.splitext(dest)[1].lower()
    is_text = ext in TEXT_EXT or data.startswith(b"#!")
    if not is_text:
        return data
    CRLF_FIXED.append((dest, data.count(b"\r\n")))
    return data.replace(b"\r\n", b"\n").replace(b"\r", b"\n")


def stage_files():
    """返回 [(安装路径(无前导/), 内容, 权限)]"""
    out = []
    del CRLF_FIXED[:]
    for src, prefix in MAP_DIRS:
        base = os.path.join(APP, src)
        for dirpath, dirnames, filenames in os.walk(base):
            dirnames.sort()
            for fn in sorted(filenames):
                rel = os.path.relpath(os.path.join(dirpath, fn), base).replace(os.sep, "/")
                if src == "root" and rel in SKIP_TOP:
                    continue
                full = os.path.join(dirpath, fn)
                with open(full, "rb") as f:
                    data = f.read()
                data = to_lf(data, rel)
                dest = (prefix + "/" + rel).lstrip("/")
                mode = 0o644
                if any(("/" + dest).startswith(s) or dest.startswith(s.lstrip("/")) for s in EXEC_SUFFIX):
                    mode = 0o755
                if dest.endswith((".sh", ".init")):
                    mode = 0o755
                out.append((dest, data, mode))
    out.sort(key=lambda x: x[0])
    return out


def apk_filelist(files):
    """OpenWrt 的 apk 包必须自带 /lib/apk/packages/<pkg>.list。

    /lib/functions.sh 里的 default_postinst 靠这个文件判断本包是否包含
    uci-defaults 脚本 / rpcd ACL / lua 文件，进而决定要不要跑初始化脚本、
    reload rpcd、清 LuCI 缓存。缺了它，postinst 会静默什么都不做
    （症状：装完 `/etc/config/dockerd` 里没有 dockerman 配置段）。
    IPK 不需要，opkg 自己会生成对应的 info/*.list。
    """
    name = PKG_NAME + ".list"
    paths = ["/" + p for p, _, _ in files] + ["/lib/apk/packages/" + name]
    content = ("\n".join(sorted(paths)) + "\n").encode()
    return [("lib/apk/packages/" + name, content, 0o644)]


# --------------------------------------------------------------- IPK

def _tar_gz(entries, mtime):
    """entries: [(name, bytes or None, mode, isdir)]

    使用 GNU tar 格式（magic "ustar  \\0"），与 OpenWrt 官方 IPK 内的 tar 一致。
    """
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w", format=tarfile.GNU_FORMAT) as tf:
        for name, data, mode, isdir in entries:
            ti = tarfile.TarInfo(name)
            ti.mtime = mtime
            ti.uid = ti.gid = 0
            ti.uname = ti.gname = ""      # 与 OpenWrt 官方 IPK 一致
            if isdir:
                ti.type = tarfile.DIRTYPE
                ti.mode = mode
                tf.addfile(ti)
            else:
                ti.mode = mode
                ti.size = len(data)
                tf.addfile(ti, io.BytesIO(data))
    return _gzip(raw.getvalue(), 9)


def _gzip(data, level=9):
    """等价于 gzip -n：mtime=0、OS=Unix（03），与 OpenWrt 官方 IPK 的 gzip 头一致。

    不用 gzip.compress()，因为它会写 OS=unknown(255) 且不便固定 XFL。
    """
    co = zlib.compressobj(level, zlib.DEFLATED, -15)
    body = co.compress(data) + co.flush()
    # XFL 恒为 0（仅提示用，解压端一律忽略），使头部与 `gzip -n` 产物逐字节一致
    hdr = b"\x1f\x8b\x08\x00" + b"\x00\x00\x00\x00" + b"\x00\x03"
    tail = struct.pack("<II", zlib.crc32(data) & 0xFFFFFFFF, len(data) & 0xFFFFFFFF)
    return hdr + body + tail


def build_ipk(files, meta, scripts, mtime):
    """OpenWrt IPK 结构（与 opkg-build 产物一致）：

        gzip( tar[ ./debian-binary, ./data.tar.gz, ./control.tar.gz ] )

    注意：这不是 Debian 的 ar 容器。opkg 只认这种 gzip(tar) 封装，
    用 ar 生成会直接报 “Malformed package file”。
    """
    entries = [(".", None, 0o755, True)]
    dirs = set()
    for path, data, mode in files:
        parts = path.split("/")[:-1]
        for i in range(1, len(parts) + 1):
            dirs.add("/".join(parts[:i]))
    for d in sorted(dirs):
        entries.append(("./" + d, None, 0o755, True))
    for path, data, mode in files:
        entries.append(("./" + path, data, mode, False))
    data_tgz = _tar_gz(entries, mtime)

    # 官方 ipkg-build 把 data.tar.gz 的字节数写进 Installed-Size
    ctrl = [
        (".", None, 0o755, True),
        ("./control", control_text(meta, "all", len(data_tgz)), 0o644, False),
        ("./postinst", scripts["post-install"].encode(), 0o755, False),
        ("./prerm", scripts["prerm"].encode(), 0o755, False),
    ]
    ctrl_tgz = _tar_gz(ctrl, mtime)

    return _tar_gz([
        ("./debian-binary", b"2.0\n", 0o644, False),
        ("./data.tar.gz", data_tgz, 0o644, False),
        ("./control.tar.gz", ctrl_tgz, 0o644, False),
    ], mtime)


def control_text(meta, arch, installed_size):
    size = installed_size
    lines = [
        "Package: %s" % meta["name"],
        "Version: %s" % meta["version"],
        "Depends: %s" % ", ".join(meta["depends"]),
        "Source: %s" % PKG_ORIGIN,
        "SourceName: %s" % meta["name"],
        "License: %s" % meta["license"],
        "Section: luci",
        "Priority: optional",
        "Architecture: %s" % arch,
        "Installed-Size: %d" % size,
        "Maintainer: %s" % meta["maintainer"],
        "Description: %s" % PKG_DESC.split("\n")[0],
    ]
    for extra in PKG_DESC.split("\n")[1:]:
        lines.append(extra)
    return ("\n".join(lines) + "\n").encode()


# --------------------------------------------------------------- 校验

def _rel(name):
    return name[2:] if name.startswith("./") else name


def verify_ipk(blob, files):
    if not blob.startswith(b"\x1f\x8b"):
        raise SystemExit("IPK: 外层不是 gzip（OpenWrt IPK = gzip(tar)）")
    outer = tarfile.open(fileobj=io.BytesIO(blob), mode="r:gz")
    names = [_rel(m.name) for m in outer.getmembers()]
    assert names == ["debian-binary", "data.tar.gz", "control.tar.gz"], names
    members = {_rel(m.name): outer.extractfile(m).read() for m in outer.getmembers()}
    assert members["debian-binary"] == b"2.0\n"
    ctrl = tarfile.open(fileobj=io.BytesIO(members["control.tar.gz"]), mode="r:gz")
    cnames = [_rel(n) for n in ctrl.getnames()]
    assert "control" in cnames, cnames
    control = ctrl.extractfile("./control").read().decode()
    data = tarfile.open(fileobj=io.BytesIO(members["data.tar.gz"]), mode="r:gz")
    got = {_rel(m.name) for m in data.getmembers() if m.isfile()}
    want = {p for p, _, _ in files}
    assert got == want, ("文件不一致", sorted(want - got)[:5], sorted(got - want)[:5])
    # 内容与权限
    for path, content, mode in files:
        m = data.getmember("./" + path)
        assert data.extractfile(m).read() == content, path
        assert m.mode == mode, (path, oct(m.mode), oct(mode))
        assert m.uid == 0 and m.gid == 0 and m.uname == ""
    for name in ("postinst", "prerm"):
        blob_s = ctrl.extractfile("./" + name).read()
        assert b"\r" not in blob_s, "control.tar.gz 的 %s 含 CRLF" % name
    return control, len(members["data.tar.gz"])


def verify_apk(blob, files):
    pkg = adbpkg.ApkPackage(blob)
    # 回归：多行描述会让 apk-tools 3 写坏 /lib/apk/db/installed（v2 database format error），
    # 导致设备上 apk/opkg 数据库整体不可用。所有元数据字段都必须单行。
    info = pkg.meta.get("info") or {}
    for field in ("name", "version", "arch", "license", "origin", "maintainer", "url", "description"):
        v = info.get(field)
        if isinstance(v, (bytes, bytearray)):
            assert b"\n" not in bytes(v) and b"\r" not in bytes(v), \
                "APK 元数据字段 %s 含换行，会写坏 apk 数据库" % field
    got = dict(pkg.files())
    want = {p for p, _, _ in files}
    assert set(got) == want, ("文件不一致", sorted(want - set(got))[:5])
    contents = {}
    for pidx, fidx, data in pkg.data_blocks:
        d = pkg.paths[pidx - 1]
        dn = (d.get("name") or b"").decode()
        fo = (d.get("files") or {}).get("_items")[fidx - 1]
        contents[(dn + "/" + (fo.get("name") or b"").decode()).lstrip("/")] = data
    for path, content, mode in files:
        if not content:
            continue
        assert contents.get(path) == content, path
        assert hashlib.sha256(content).digest() == got[path].get("hash"), path
        assert (got[path].get("acl") or {}).get("mode") == mode, (path, got[path].get("acl"))
    for k, v in (pkg.meta.get("scripts") or {}).items():
        if isinstance(v, (bytes, bytearray)):
            assert b"\r" not in bytes(v), "APK scripts.%s 含 CRLF" % k
    return pkg


def main():
    argv = sys.argv[1:]
    version = None
    if "--version" in argv:
        version = argv[argv.index("--version") + 1]
    version = version or os.environ.get("PKG_VERSION") or time.strftime("%Y.%m.%d") + "-r1"
    mtime = int(os.environ.get("SOURCE_DATE_EPOCH") or time.time())

    files = stage_files()
    if CRLF_FIXED:
        print("注意：以下文件源码为 CRLF，已自动转成 LF（请修正编辑器设置）")
        for name, n in CRLF_FIXED:
            print("  %-64s CRLF=%d" % (name, n))
        print()
    meta = {
        "name": PKG_NAME,
        "version": version,
        "description": PKG_DESC.replace("\n", "\n ").strip(),
        "arch": "all",                 # ipk 用 all；apk 侧会转成 noarch
        "license": PKG_LICENSE,
        "origin": PKG_ORIGIN,
        "maintainer": PKG_MAINTAINER,
        "url": PKG_URL,
        "depends": PKG_DEPS,
        "installed-size": sum(len(d) for _, d, _ in files),
        "build-time": mtime,
    }
    scripts = {
        "post-install": POSTINST,
        "post-upgrade": POSTINST,
        "prerm": PRERM,
    }

    os.makedirs(OUT, exist_ok=True)

    # --- IPK
    ipk = build_ipk(files, dict(meta, _files=files), scripts, mtime)
    ipk_path = os.path.join(OUT, "%s_%s_all.ipk" % (PKG_NAME, version))
    open(ipk_path, "wb").write(ipk)
    control, dsize = verify_ipk(ipk, files)

    # --- APK
    apk_meta = dict(meta)
    apk_meta["arch"] = "noarch"
    apk_files = list(files) + apk_filelist(files)
    apk = adbpkg.build_apk(apk_files, apk_meta, {
        "post-install": POSTINST,
        "post-upgrade": POSTINST,
        "pre-deinstall": PRERM,
    }, mtime=mtime)
    apk_path = os.path.join(OUT, "%s-%s.apk" % (PKG_NAME, version))
    open(apk_path, "wb").write(apk)
    pkg = verify_apk(apk, apk_files)

    print("打包完成：%d 个文件，%d 字节（未压缩）\n" % (len(files), meta["installed-size"]))
    for p in (ipk_path, apk_path):
        print("  %s\n    %d 字节  sha256=%s" % (
            os.path.relpath(p, ROOT), os.path.getsize(p),
            hashlib.sha256(open(p, "rb").read()).hexdigest()[:32]))
    print("\nIPK control:\n" + "".join("  " + l + "\n" for l in control.strip().split("\n")))
    print("APK 结构: %s，DATA 块 %d 个，scripts=%s" % (
        pkg.block_info, len(pkg.data_blocks),
        [k for k, v in (pkg.meta.get("scripts") or {}).items() if v]))

    # --- 校验和清单
    sums = []
    for item in (ipk_path, apk_path):
        with open(item, "rb") as f:
            sums.append("%s  %s" % (hashlib.sha256(f.read()).hexdigest(),
                                    os.path.basename(item)))
    with open(os.path.join(OUT, "SHA256SUMS"), "w", newline="\n") as f:
        f.write("\n".join(sums) + "\n")

    print("\n文件清单:")
    for path, data, mode in files:
        print("  %s  %-58s %6d" % (oct(mode)[2:].rjust(4, "0"), path, len(data)))


if __name__ == "__main__":
    main()
