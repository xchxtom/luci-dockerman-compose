#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""apk-tools v3 (ADB) 包格式的读写实现。

格式来源（apk-tools 3.0.x 源码）：
  src/adb.h        容器头 / 块结构 / 值类型
  src/adb.c        blob、int、object 的写入与对齐规则
  src/adb_comp.c   容器封装：b"ADB" + 压缩算法标识 + 压缩流
  src/app_mkpkg.c  打包流程（info / paths / files / DATA 块 / 校验字段）
  src/apk_adb.c    各对象 schema 的字段顺序

容器结构：
  b"ADB" + b"d"        -> 后面是 raw deflate 流（'.' 表示不压缩）
  解压后 : uint32 magic("ADB.") + uint32 schema("pckg")
           块0  type=0 : 对象池（自描述，字段顺序由 schema 名决定）
           块1+ type=1 : 签名（可选，未签名则没有）
           块n  type=2 : 文件数据，前 8 字节为 path_idx/file_idx
"""

import hashlib
import io
import json
import struct
import zlib

MAGIC = 0x2E424441                 # "ADB."
SCHEMA_PACKAGE = 0x676B6370        # "pckg"

T_SPECIAL = 0x00000000
T_INT = 0x10000000
T_INT32 = 0x20000000
T_INT64 = 0x30000000
T_BLOB8 = 0x80000000
T_BLOB16 = 0x90000000
T_BLOB32 = 0xA0000000
T_ARRAY = 0xD0000000
T_OBJECT = 0xE0000000
T_ERROR = 0xF0000000
T_MASK = 0xF0000000
V_MASK = 0x0FFFFFFF

BLOCK_ALIGN = 8
BLOCK_ADB, BLOCK_SIG, BLOCK_DATA, BLOCK_EXT = 0, 1, 2, 3

# 字段顺序严格对应 apk_adb.c 里的 ADB_FIELD 顺序（索引从 1 开始，0 是条目数）
SCHEMA = {
    "pckg": ["info", "paths", "scripts", "triggers", "replaces-priority"],
    "info": ["name", "version", "hashes", "description", "arch", "license",
             "origin", "maintainer", "url", "repo-commit", "build-time",
             "installed-size", "file-size", "provider-priority", "depends",
             "provides", "replaces", "install-if", "recommends", "layer", "tags"],
    "dir": ["name", "acl", "files"],
    "file": ["name", "acl", "size", "mtime", "hash", "target"],
    "acl": ["mode", "user", "group", "xattrs"],
    "dep": ["name", "version", "match"],
    "scripts": ["trigger", "pre-install", "post-install", "pre-deinstall",
                "post-deinstall", "pre-upgrade", "post-upgrade"],
}

ARRAY_ITEM = {"paths": "dir", "files": "file", "depends": "dep",
              "provides": "dep", "replaces": "dep", "install-if": "dep",
              "recommends": "dep", "triggers": "str", "tags": "str",
              "xattrs": "str"}


def align(n, a=BLOCK_ALIGN):
    return (n + a - 1) // a * a


# ---------------------------------------------------------------- 读取

class Reader:
    def __init__(self, pool):
        self.pool = pool

    def blob(self, val):
        t = val & T_MASK
        off = val & V_MASK
        if t == T_BLOB8:
            ln = self.pool[off]
            return self.pool[off + 1:off + 1 + ln]
        if t == T_BLOB16:
            ln, = struct.unpack_from("<H", self.pool, off)
            return self.pool[off + 2:off + 2 + ln]
        if t == T_BLOB32:
            ln, = struct.unpack_from("<I", self.pool, off)
            return self.pool[off + 4:off + 4 + ln]
        return b""

    def int(self, val):
        t = val & T_MASK
        off = val & V_MASK
        if t == T_INT:
            return off
        if t == T_INT32:
            return struct.unpack_from("<I", self.pool, off)[0]
        if t == T_INT64:
            return struct.unpack_from("<Q", self.pool, off)[0]
        return 0

    def entries(self, val):
        """对象/数组池：[u32 num_entries][value...]，num_entries 含自身，故值个数为 n-1"""
        off = val & V_MASK
        n, = struct.unpack_from("<I", self.pool, off)
        return [struct.unpack_from("<I", self.pool, off + 4 * i)[0] for i in range(1, n)]

    def obj(self, val, name):
        """把对象解码成 {字段名: python 值}

        注意：apk-tools 写入时数组也用 ADB_TYPE_OBJECT 标记（adb_wo_obj →
        adb_w_obj），真正的类型由 schema 决定，所以这里按 schema 名判断。
        """
        if (val & T_MASK) not in (T_OBJECT, T_ARRAY):
            return {}
        fields = SCHEMA.get(name, [])
        out = {}
        if name in ARRAY_ITEM:
            item = ARRAY_ITEM[name]
            out["_items"] = [self.decode(v, item) for v in self.entries(val)]
            return out
        for i, v in enumerate(self.entries(val)):
            key = fields[i] if i < len(fields) else "field%d" % (i + 1)
            out[key] = self.decode(v, key)
        return out

    def decode(self, val, name):
        if val == 0:
            return None
        t = val & T_MASK
        if t == T_INT or t == T_INT32 or t == T_INT64:
            return self.int(val)
        if t in (T_BLOB8, T_BLOB16, T_BLOB32):
            return self.blob(val)
        if t in (T_ARRAY, T_OBJECT):
            return self.obj(val, name)
        return None


class ApkPackage:
    """解析 .apk（apk-tools v3）文件。"""

    def __init__(self, data):
        self.raw = data
        self.compress = data[3:4].decode("latin-1") if data[:3] == b"ADB" else None
        inner = self._unwrap(data)
        self.inner = inner
        magic, schema = struct.unpack_from("<II", inner, 0)
        if magic != MAGIC:
            raise ValueError("不是 ADB 容器: magic=%08x" % magic)
        self.schema = schema
        self.adb = None
        self.data_blocks = []          # [(path_idx, file_idx, bytes)]
        self.block_info = []
        self._read_blocks(inner[8:])
        self.meta = Reader(self.adb).obj(struct.unpack_from("<I", self.adb, 4)[0], "pckg")

    @staticmethod
    def _unwrap(data):
        if data[:3] != b"ADB":
            raise ValueError("缺少 ADB 头")
        kind = data[3:4]
        if kind == b".":
            return data
        if kind == b"d":
            return zlib.decompressobj(-15).decompress(data[4:])
        if kind == b"c":
            # {"ADBc"} + struct adb_compression_spec {u8 alg, u8 level} 之后是压缩流
            alg, level = data[4], data[5]
            body = data[6:]
            if alg == 1:
                return zlib.decompressobj(-15).decompress(body)
            if alg == 2:
                import zstandard
                return zstandard.ZstdDecompressor().decompressobj().decompress(body)
            return body
        raise ValueError("未知压缩标识: %r" % kind)

    def _read_blocks(self, buf):
        off = 0
        while off + 4 <= len(buf):
            ts, = struct.unpack_from("<I", buf, off)
            t = ts >> 30
            if t == BLOCK_EXT:
                xsz, = struct.unpack_from("<Q", buf, off + 8)
                hdr, rawsize = 16, xsz
            else:
                hdr, rawsize, t = 4, ts & 0x3FFFFFFF, t
            if rawsize < hdr or off + rawsize > len(buf):
                break
            payload = buf[off + hdr:off + rawsize]
            self.block_info.append((t, len(payload)))
            if t == BLOCK_ADB and self.adb is None:
                self.adb = payload
            elif t == BLOCK_DATA:
                pidx, fidx = struct.unpack_from("<II", payload, 0)
                self.data_blocks.append((pidx, fidx, payload[8:]))
            off += align(rawsize)

    # -------- 便捷视图
    @property
    def info(self):
        return self.meta.get("info") or {}

    @property
    def paths(self):
        return (self.meta.get("paths") or {}).get("_items") or []

    def files(self):
        """返回 [(完整路径, file obj)]"""
        out = []
        for d in self.paths:
            base = (d.get("name") or b"").decode("utf-8", "replace")
            for f in (d.get("files") or {}).get("_items") or []:
                name = (f.get("name") or b"").decode("utf-8", "replace")
                out.append(((base + "/" + name).lstrip("/"), f))
        return out

    def describe(self):
        i = self.info
        def s(k):
            v = i.get(k)
            return v.decode("utf-8", "replace") if isinstance(v, bytes) else v
        deps = []
        for d in (i.get("depends") or {}).get("_items") or []:
            n = (d.get("name") or b"").decode()
            v = (d.get("version") or b"").decode()
            deps.append(n + ("=" + v if v else ""))
        return {
            "name": s("name"), "version": s("version"), "arch": s("arch"),
            "description": s("description"), "license": s("license"),
            "origin": s("origin"), "maintainer": s("maintainer"), "url": s("url"),
            "installed-size": i.get("installed-size"), "depends": deps,
            "provides": [(d.get("name") or b"").decode()
                         for d in (i.get("provides") or {}).get("_items") or []],
            "files": len(self.files()),
            "data-blocks": len(self.data_blocks),
            "scripts": [k for k, v in (self.meta.get("scripts") or {}).items() if v],
        }


def read_file(path):
    with open(path, "rb") as f:
        return ApkPackage(f.read())


# ---------------------------------------------------------------- 写入
#
# 完全按 apk-tools 的 adb_w_* 规则生成对象池：
#   blob    : [len:u8|u16|u32][data]，对齐 = 前缀长度
#   int     : < 0x10000000 内联；< 2^32 用 INT_32；否则 INT_64（4 字节对齐）
#   object  : [num_entries:u32][value...]，4 字节对齐，尾部 NULL 截断
#   num_entries 含自身，所以 k 个字段时写 k+1

class Writer:
    def __init__(self):
        self.buf = bytearray(8)          # struct adb_hdr

    def _put(self, data, alignment=1):
        pad = (-len(self.buf)) % alignment
        if pad:
            self.buf += b"\0" * pad
        off = len(self.buf)
        self.buf += data
        return off

    def blob(self, data):
        if isinstance(data, str):
            data = data.encode()
        n = len(data)
        if n == 0:
            return 0
        if n > 0xFFFF:
            return T_BLOB32 | self._put(struct.pack("<I", n) + data, 4)
        if n > 0xFF:
            return T_BLOB16 | self._put(struct.pack("<H", n) + data, 2)
        return T_BLOB8 | self._put(bytes([n]) + data, 1)

    def blob_raw(self, data):
        """返回 (value, 数据区偏移)，便于事后原地改写（用于 hashes）"""
        n = len(data)
        if n <= 0xFF:
            val = self.blob(data)
            return val, (val & V_MASK) + 1
        if n <= 0xFFFF:
            val = self.blob(data)
            return val, (val & V_MASK) + 2
        val = self.blob(data)
        return val, (val & V_MASK) + 4

    def int(self, v):
        if v >= 0x100000000:
            return T_INT64 | self._put(struct.pack("<Q", v), 4)
        if v >= 0x10000000:
            return T_INT32 | self._put(struct.pack("<I", v), 4)
        return T_INT | v

    def obj(self, values):
        n = len(values)
        while n > 0 and values[n - 1] == 0:
            n -= 1
        if n == 0:
            return 0
        # values[0] 是占位（索引 0 = 条目数），所以槽位数就是 n
        raw = struct.pack("<I", n) + b"".join(struct.pack("<I", v) for v in values[1:n])
        return T_OBJECT | self._put(raw, 4)


def _block(btype, payload):
    rawsize = 4 + len(payload)
    if rawsize >= 0x3FFFFFFF:
        raise ValueError("块过大")
    out = struct.pack("<I", (btype << 30) | rawsize) + payload
    return out + b"\0" * ((-len(out)) % BLOCK_ALIGN)


DEP_FIELDS = ("name", "version", "match")
SCRIPT_FIELDS = ("trigger", "pre-install", "post-install", "pre-deinstall",
                 "post-deinstall", "pre-upgrade", "post-upgrade")


def build_apk(files, meta, scripts=None, compress=True, mtime=0):
    """生成 .apk 字节串。

    files  : [(路径(不含前导 /), 内容 bytes, 权限位)]
    meta   : name / version / description / arch / license / origin /
             maintainer / url / depends[] / provides[]
    scripts: {post-install: "..."} 等
    """
    scripts = scripts or {}
    dirs = {}
    for path, data, mode in files:
        d, _, n = path.rpartition("/")
        dirs.setdefault(d, []).append((n, data, mode))
    for d in dirs:
        dirs[d].sort(key=lambda x: x[0].encode())
    if "" not in dirs:
        dirs[""] = []
    order = [""] + sorted([d for d in dirs if d], key=lambda s: s.encode())

    w = Writer()
    info = [0] * 22          # 索引 1..21
    pkg = [0] * 6

    # --- 1) 字符串/整数元数据（顺序同 app_mkpkg.c 的 assign_fields）
    info[1] = w.blob(meta["name"])
    info[2] = w.blob(meta["version"])
    if meta.get("description"):
        info[4] = w.blob(meta["description"])
    info[5] = w.blob(meta.get("arch") or "noarch")
    for idx, key in ((6, "license"), (7, "origin"), (8, "maintainer"), (9, "url")):
        if meta.get(key):
            info[idx] = w.blob(meta[key])
    if meta.get("build-time"):
        info[11] = w.int(int(meta["build-time"]))
    if meta.get("provider-priority"):
        info[14] = w.int(int(meta["provider-priority"]))

    def dep_array(deps):
        items = []
        for d in deps or []:
            name, ver, match = (list(d) + [None, None, None])[:3] if isinstance(d, (list, tuple)) else (d, None, None)
            v = [0] * 4
            v[1] = w.blob(name)
            if ver:
                v[2] = w.blob(ver)
            if match:
                v[3] = w.int(int(match))
            items.append((name, w.obj(v)))
        items.sort(key=lambda x: x[0].encode())      # 数组必须有序（apk 用二分查找）
        return w.obj([0] + [v for _, v in items])

    if meta.get("depends"):
        info[15] = dep_array(meta["depends"])
    if meta.get("provides"):
        info[16] = dep_array(meta["provides"])

    # --- 2) 目录与文件
    path_vals = []
    data_plan = []            # (path_idx, file_idx, bytes)
    for i, d in enumerate(order, start=1):
        fvals = []
        for j, (name, data, mode) in enumerate(dirs[d], start=1):
            fv = [0] * 7
            fv[1] = w.blob(name)
            fv[5] = w.blob(hashlib.sha256(data).digest())
            fv[4] = w.int(mtime)
            fv[3] = w.int(len(data))
            acl = [0] * 5
            acl[1] = w.int(mode & 0o7777)
            acl[2] = w.blob(b"root")
            acl[3] = w.blob(b"root")
            fv[2] = w.obj(acl)
            fvals.append(w.obj(fv))
            if data:
                data_plan.append((i, j, data))
        dv = [0] * 4
        dv[1] = w.blob(d) if d else 0
        dacl = [0] * 5
        dacl[1] = w.int(0o755)
        dacl[2] = w.blob(b"root")
        dacl[3] = w.blob(b"root")
        dv[2] = w.obj(dacl)
        dv[3] = w.obj([0] + fvals)
        path_vals.append(w.obj(dv))

    # --- 3) installed-size 与 hashes 占位（稍后填 sha256）
    info[12] = w.int(int(meta.get("installed-size") or sum(len(f[1]) for f in files) or 1))
    hashes_val, hashes_off = w.blob_raw(b"\0" * 20)
    info[3] = hashes_val

    # --- 4) 组装
    pkg[1] = w.obj(info)
    pkg[2] = w.obj([0] + path_vals)
    if any(scripts.get(k) for k in SCRIPT_FIELDS):
        sc = [0] * 8
        for k, key in enumerate(SCRIPT_FIELDS, start=1):
            if scripts.get(key):
                sc[k] = w.blob(scripts[key])
        pkg[3] = w.obj(sc)
    if meta.get("replaces-priority"):
        pkg[5] = w.int(int(meta["replaces-priority"]))
    root = w.obj(pkg)

    buf = bytes(w.buf)
    buf = buf[:4] + struct.pack("<I", root) + buf[8:]
    # hashes = sha256(对象池) 的前 20 字节，原地写入
    digest = hashlib.sha256(buf).digest()[:20]
    buf = buf[:hashes_off] + digest + buf[hashes_off + 20:]

    inner = struct.pack("<II", MAGIC, SCHEMA_PACKAGE) + _block(BLOCK_ADB, buf)
    for pidx, fidx, data in data_plan:
        inner += _block(BLOCK_DATA, struct.pack("<II", pidx, fidx) + data)

    if not compress:
        return inner
    c = zlib.compressobj(9, zlib.DEFLATED, -15)
    return b"ADBd" + c.compress(inner) + c.flush()


if __name__ == "__main__":
    import sys
    if len(sys.argv) < 2:
        print("用法: adbpkg.py <pkg.apk> [...]")
        sys.exit(1)
    for p in sys.argv[1:]:
        try:
            pkg = read_file(p)
            print("=" * 70)
            print(p, pkg.block_info)
            print(json.dumps(pkg.describe(), ensure_ascii=False, indent=2))
        except Exception as e:
            print(p, "解析失败:", e)

