#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""APK 与 OpenWrt apk 生态的兼容性回归测试

背景（都是实机踩出来的坑）：

1) 描述字段多行 -> 写坏 /lib/apk/db/installed
   apk-tools 3.x 安装时会把包的 description 原样写进 /lib/apk/db/installed。
   如果 description 含换行，它写进去以后自己的 v2 解析器读不回来，
   之后任何 apk/opkg 命令都报 `v2 database format error`，
   整台设备的包管理直接瘫痪（必须手工改库才能救）。

2) 缺 /lib/apk/packages/<pkg>.list -> 安装脚本里的初始化根本不执行
   /lib/functions.sh 的 default_postinst 靠这个文件判断包内是否含
   /etc/uci-defaults/、/usr/share/rpcd/acl.d/、/usr/lib/lua/luci/ 等路径，
   从而决定要不要跑 uci-defaults、reload rpcd、清 LuCI 缓存。
   缺了它，postinst 静默跳过一切 —— 症状是装完 `/etc/config/dockerd`
   里没有 dockerman 配置段，页面打开一堆默认值都取不到。
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
APP = os.path.join(ROOT, "applications", "luci-app-dockerman")
sys.path.insert(0, os.path.join(ROOT, "tools"))
import adbpkg  # noqa: E402

ok = fail = 0


def check(cond, name, extra=None):
    global ok, fail
    if cond:
        ok += 1
        print("  PASS  %s" % name)
    else:
        fail += 1
        print("  FAIL  %s%s" % (name, ("" if extra is None else "  -> %r" % (extra,))))


def latest_apk():
    d = os.path.join(ROOT, "dist", "packages")
    cands = [f for f in os.listdir(d) if f.endswith(".apk")]
    if not cands:
        return None
    cands.sort(key=lambda f: os.path.getmtime(os.path.join(d, f)))
    return os.path.join(d, cands[-1])


print("== 打包脚本里的描述常量 ==")
import build_packages as bp  # noqa: E402

check("\n" not in bp.PKG_DESC, "PKG_DESC 不含换行")
check("\r" not in bp.PKG_DESC, "PKG_DESC 不含 CR")
check(len(bp.PKG_DESC.strip()) > 0, "PKG_DESC 非空")

print("\n== 构建产物（最新的 apk）==")
apk = latest_apk()
if not apk:
    print("  SKIP  没有找到 dist/packages/*.apk，先运行 tools/build_packages.py")
else:
    pkg = adbpkg.ApkPackage(open(apk, "rb").read())
    info = pkg.meta.get("info") or {}

    # --- 坑 1：元数据一律单行
    for field in ("name", "version", "arch", "license", "origin",
                  "maintainer", "url", "description"):
        v = info.get(field)
        if not isinstance(v, (bytes, bytearray)):
            continue
        v = bytes(v)
        check(b"\n" not in v and b"\r" not in v,
              "元数据 %s 单行" % field, v[:60])
    desc = bytes(info.get("description") or b"")
    check(desc.count(b"\n") == 0, "description 无换行（否则写坏 apk 数据库）", desc[:60])

    # --- 坑 2：必须自带 /lib/apk/packages/<name>.list
    files = dict(pkg.files())
    listpath = "lib/apk/packages/%s.list" % bp.PKG_NAME
    check(listpath in files, "包含 %s" % listpath, sorted(files)[:3])

    if listpath in files:
        # 取内容
        contents = {}
        for pidx, fidx, data in pkg.data_blocks:
            d = pkg.paths[pidx - 1]
            dn = (d.get("name") or b"").decode()
            fo = (d.get("files") or {}).get("_items")[fidx - 1]
            contents[(dn + "/" + (fo.get("name") or b"").decode()).lstrip("/")] = data
        body = contents.get(listpath, b"").decode("utf-8", "replace")
        lines = [l for l in body.split("\n") if l.strip()]
        check(body.endswith("\n"), "文件清单以换行结尾")
        check(all(l.startswith("/") for l in lines), "清单里都是绝对路径", lines[:3])

        # default_postinst 关心的三类路径必须出现在清单里
        for need in ("/etc/uci-defaults/luci-app-dockerman",
                     "/usr/share/rpcd/acl.d/luci-app-dockerman.json",
                     "/usr/lib/lua/luci/controller/dockerman.lua",
                     "/usr/lib/lua/luci/model/docker.lua"):
            check(need in lines, "清单包含 %s" % need)
        check("/" + listpath in lines, "清单包含自身")
        missing = [l for l in lines if l.lstrip("/") not in files]
        check(not missing, "清单条目都能在包内找到", missing[:3])

    # --- 依赖里必须有 luci-lib-jsonc，且不能依赖已消失的 luci-lib-docker
    deps = [d.get("name", b"").decode() if isinstance(d.get("name"), bytes)
            else str(d.get("name")) for d in (info.get("depends") or {}).get("_items", [])]
    check("luci-lib-jsonc" in deps, "依赖含 luci-lib-jsonc", deps)
    check("luci-lib-docker" not in deps, "不强制依赖 luci-lib-docker（已自带兜底副本）", deps)

    # --- 脚本必须存在且用 LF
    scr = pkg.meta.get("scripts") or {}
    for k in ("post-install", "post-upgrade", "pre-deinstall"):
        v = scr.get(k)
        check(isinstance(v, (bytes, bytearray)) and len(v) > 0, "含 %s 脚本" % k)
        if isinstance(v, (bytes, bytearray)):
            check(b"\r" not in bytes(v), "%s 无 CRLF" % k)

print("\n结果: %d 通过, %d 失败" % (ok, fail))
sys.exit(1 if fail else 0)
