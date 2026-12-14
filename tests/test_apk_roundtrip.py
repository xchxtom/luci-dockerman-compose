#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""回环测试：把真实 OpenWrt .apk 拆开再用我们的写入器重建，验证格式实现正确。

用法:
    python tests/test_apk_roundtrip.py <某个真实.apk> [...]

判定标准：
  1. 重建包能被解析器完整读出
  2. 文件清单、权限、大小、sha256 与原包一致
  3. 元数据（名称/版本/描述/依赖…）一致
  4. 每个 DATA 块的 path_idx/file_idx 指向的路径与内容正确
"""

import hashlib
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "tools"))
import adbpkg  # noqa: E402

ok = fail = 0


def check(name, cond, detail=""):
    global ok, fail
    if cond:
        ok += 1
        print("  PASS  %s" % name)
    else:
        fail += 1
        print("  FAIL  %s  %s" % (name, detail))


def extract(pkg):
    """从 DATA 块还原文档内容"""
    out = {}
    for pidx, fidx, data in pkg.data_blocks:
        d = pkg.paths[pidx - 1]
        dname = (d.get("name") or b"").decode()
        fo = (d.get("files") or {}).get("_items")[fidx - 1]
        fname = (fo.get("name") or b"").decode()
        out[(dname + "/" + fname).lstrip("/")] = data
    return out


def roundtrip(path):
    print("=" * 72)
    print(path)
    src = adbpkg.read_file(path)
    contents = extract(src)
    files = []
    for full, fo in src.files():
        acl = fo.get("acl") or {}
        files.append((full, contents.get(full, b""), acl.get("mode") or 0o644))
    files.sort(key=lambda x: x[0])

    meta = {
        "name": src.info["name"].decode(),
        "version": src.info["version"].decode(),
        "description": (src.info.get("description") or b"").decode(),
        "arch": (src.info.get("arch") or b"noarch").decode(),
        "license": (src.info.get("license") or b"").decode() or None,
        "origin": (src.info.get("origin") or b"").decode() or None,
        "maintainer": (src.info.get("maintainer") or b"").decode() or None,
        "url": (src.info.get("url") or b"").decode() or None,
        "installed-size": src.info.get("installed-size"),
        "depends": [(d.get("name") or b"").decode() for d in
                    (src.info.get("depends") or {}).get("_items") or []],
    }
    scripts = {k: v for k, v in (src.meta.get("scripts") or {}).items()
               if isinstance(v, bytes) and v}

    blob = adbpkg.build_apk(files, meta, scripts)
    dst = adbpkg.ApkPackage(blob)

    check("容器可解析", dst.meta.get("info") is not None)
    check("名称一致", dst.info.get("name") == src.info.get("name"),
          (dst.info.get("name"), src.info.get("name")))
    check("版本一致", dst.info.get("version") == src.info.get("version"))
    check("描述一致", dst.info.get("description") == src.info.get("description"))
    check("架构一致", dst.info.get("arch") == src.info.get("arch"))
    check("文件数一致", len(dst.files()) == len(src.files()),
          (len(dst.files()), len(src.files())))
    check("DATA 块数一致", len(dst.data_blocks) == len(src.data_blocks))

    dst_files = dict(dst.files())
    same_mode = same_hash = 0
    for full, fo in src.files():
        dfo = dst_files.get(full)
        if dfo is None:
            continue
        if (dfo.get("acl") or {}).get("mode") == (fo.get("acl") or {}).get("mode"):
            same_mode += 1
        if dfo.get("hash") == fo.get("hash"):
            same_hash += 1
    check("权限全部一致", same_mode == len(src.files()), "%d/%d" % (same_mode, len(src.files())))
    check("sha256 全部一致", same_hash == len(src.files()), "%d/%d" % (same_hash, len(src.files())))

    # 数据块回填正确性
    dst_contents = extract(dst)
    bad = [p for p, data in contents.items() if dst_contents.get(p) != data]
    check("DATA 块内容一致", not bad, bad[:3])

    # hashes 字段 = sha256(对象池) 前 20 字节（计算时该字段仍为 0，写入后才填回）
    pool = bytearray(dst.adb)
    stored = dst.info.get("hashes") or b""
    idx = pool.find(stored) if stored else -1
    if idx > 0 and pool[idx - 1] == len(stored):
        pool[idx:idx + len(stored)] = b"\0" * len(stored)
        expect = hashlib.sha256(bytes(pool)).digest()[:20]
    else:
        expect = b""
    check("hashes 字段自校验", stored == expect,
          (stored[:8], expect[:8]))

    # 目录数组有序（apk 用二分查找）
    names = [(d.get("name") or b"") for d in dst.paths[1:]]
    check("paths 目录有序", names == sorted(names))

    print("  原始 %d 字节 / 重建 %d 字节" % (len(src.raw), len(blob)))


def main():
    paths = sys.argv[1:]
    if not paths:
        print(__doc__)
        return 1
    for p in paths:
        roundtrip(p)
    print("\n结果: ok=%d fail=%d" % (ok, fail))
    return 0 if fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
