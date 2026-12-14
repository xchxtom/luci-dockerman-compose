#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""回归测试：luci.docker 模块（Docker Engine API 客户端）必须可用。

历史问题（2026.11.18-r2 用户实测）：
  装完包后 LuCI 任何页面都报
    /usr/lib/lua/luci/model/docker.lua:6: module 'luci.docker' not found
  且报错发生在 dispatcher 的 menu_json 阶段 → **整个后台进不去**。

根因：luci.docker 由独立包 luci-lib-docker 提供，之前误判「代码没用到」把它从
依赖中去掉，而 model/docker.lua 第 6 行确实是硬 require。

修复：本包自带兜底副本 root/usr/lib/lua/luci/dockerman/docker.lua
（来源 luci-lib-docker v0.3.4），model/docker.lua 改为
pcall(require,"luci.docker") 优先、失败回退自带副本。

本测试用 lupa 在桩环境下真实加载该模块并调用 new()。
"""

import os
import sys
import tarfile
import io

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
APP = os.path.join(ROOT, "applications", "luci-app-dockerman")
LIB = os.path.join(APP, "root", "usr", "lib", "lua", "luci", "dockerman", "docker.lua")
MODEL = os.path.join(APP, "luasrc", "model", "docker.lua")
PKGDIR = os.path.join(ROOT, "dist", "packages")

ok = fail = 0


def check(cond, label, extra=""):
    global ok, fail
    if cond:
        ok += 1
        print("  PASS  " + label)
    else:
        fail += 1
        print("  FAIL  " + label + (("  -> " + str(extra)) if extra else ""))


# ------------------------------------------------------------ 1. 文件与源码

print("== 兜底模块文件 ==")
check(os.path.isfile(LIB), "存在 root/usr/lib/lua/luci/dockerman/docker.lua")
lib_src = open(LIB, encoding="utf-8").read() if os.path.isfile(LIB) else ""
check(b"\r" not in lib_src.encode(), "模块无 CRLF")
check("function _docker.new" in lib_src, "含 _docker.new")
check(lib_src.rstrip().endswith("return _docker"), "以 return _docker 结尾")

print("== model/docker.lua 加载逻辑 ==")
model_src = open(MODEL, encoding="utf-8").read()
check('pcall(require, "luci.docker")' in model_src, "优先 pcall require luci.docker")
check('require "luci.dockerman.docker"' in model_src, "缺失时回退自带副本")
# 不允许出现裸的 local x = require "luci.docker"
bare = [l for l in model_src.splitlines()
        if "luci.docker" in l and "pcall" not in l and "require" in l
        and not l.strip().startswith("--") and "luci.dockerman.docker" not in l]
check(not bare, "不存在裸 require luci.docker", bare)

# ------------------------------------------------------------ 2. 真实加载

print("== lupa 桩环境加载 ==")
try:
    import lupa
except ImportError:
    print("  SKIP  未安装 lupa")
    lupa = None

if lupa and lib_src:
    L = lupa.LuaRuntime(unpack_returned_tuples=True)
    L.execute(
        """
        package.preload['nixio'] = function()
            return { AF_UNIX = 1, SOCK_STREAM = 1, socket = function() end }
        end
        package.preload['nixio.util'] = function() return {} end
        package.preload['nixio.fs'] = function()
            return { stat = function() end, access = function() end }
        end
        package.preload['luci.util'] = function()
            return { urlencode = function(s) return s end }
        end
        package.preload['luci.jsonc'] = function()
            return { stringify = function() return "" end, parse = function() return {} end }
        end
        package.preload['luci.ltn12'] = function() return {} end
        luci = { util = { urlencode = function(s) return s end } }
        """
    )
    compiled = L.eval("function(s) return load(s) end")(lib_src)
    check(compiled is not None, "Lua 语法编译通过")
    L.execute("MOD = (function() " + lib_src + " end)()")
    check(L.eval("MOD.new ~= nil"), "导出 new()")

    L.execute('D = MOD.new({ socket_path = "/var/run/docker.sock" })')
    check(L.eval('D.options.socket_path == "/var/run/docker.sock"'),
          "new(socket_path) 生效", L.eval("D.options.socket_path"))

    L.execute('D2 = MOD.new({ host = "192.168.1.1", port = 2375 })')
    check(L.eval('D2.options.host == "192.168.1.1" and D2.options.port == 2375'),
          "new(host,port) 生效")

    need = ["containers.list", "containers.remove", "images.create", "images.list",
            "networks.list", "volumes.list", "exec.start", "version", "info", "_ping", "df"]
    missing = [n for n in need if not L.eval("D." + n + " ~= nil")]
    check(not missing, "model/docker.lua 需要的 API 齐全", missing)


# ------------------------------------------------------------ 3. 包内产物

print("== 安装包内含模块 ==")
if os.path.isdir(PKGDIR) and any(f.endswith(".ipk") for f in os.listdir(PKGDIR)):
    ipk = os.path.join(PKGDIR, sorted(f for f in os.listdir(PKGDIR) if f.endswith(".ipk"))[-1])
    blob = open(ipk, "rb").read()
    outer = tarfile.open(fileobj=io.BytesIO(blob), mode="r:gz")
    m = {(n.name[2:] if n.name.startswith("./") else n.name): outer.extractfile(n).read()
         for n in outer.getmembers() if n.isfile()}
    data = tarfile.open(fileobj=io.BytesIO(m["data.tar.gz"]), mode="r:gz")
    names = [n[2:] if n.startswith("./") else n for n in data.getnames()]
    check("usr/lib/lua/luci/dockerman/docker.lua" in names,
          "IPK 含 usr/lib/lua/luci/dockerman/docker.lua")
    check("usr/lib/lua/luci/model/docker.lua" in names, "IPK 含 model/docker.lua")
    ctrl = tarfile.open(fileobj=io.BytesIO(m["control.tar.gz"]), mode="r:gz")
    control = ctrl.extractfile("./control").read().decode()
    check("luci-lib-jsonc" in control, "control 依赖含 luci-lib-jsonc", control.splitlines()[2])
    check("luci-lib-docker" not in control, "control 不再强制依赖 luci-lib-docker")
else:
    print("  SKIP  无 .ipk 产物")

print("\n结果: %d 通过, %d 失败" % (ok, fail))
sys.exit(1 if fail else 0)
