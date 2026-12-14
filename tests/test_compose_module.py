"""用嵌入式 Lua 运行时对 luci-app-dockerman 的 compose 模块做单元测试。

通过 "虚拟根" (/vroot -> 本地临时目录) 模拟路由器文件系统，
并桩掉 nixio.fs / luci.sys / luci.model.uci。
"""
import os
import sys
import shutil
import tempfile

from lupa import LuaRuntime

APP_SRC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "applications", "luci-app-dockerman")

lua = LuaRuntime(unpack_returned_tuples=True)

base = tempfile.mkdtemp(prefix="dctest-").replace("\\", "/")

ROOT = "/root/docker-compose"

os.makedirs(base + ROOT + "/immich")
os.makedirs(base + ROOT + "/alist")
os.makedirs(base + "/srv/data")
os.makedirs(base + "/mnt/sda1")
with open(base + ROOT + "/immich/docker-compose.yml", "w", encoding="utf-8") as f:
    f.write("services:\n  app:\n    image: nginx\n")
with open(base + ROOT + "/immich/.env", "w", encoding="utf-8") as f:
    f.write("TZ=Asia/Shanghai\n")
with open(base + ROOT + "/alist/compose.yaml", "w", encoding="utf-8") as f:
    f.write("services:\n  alist:\n    image: xhofe/alist\n")


def real(p):
    """把所有绝对路径映射到本地临时目录，模拟路由器的根文件系统"""
    if not isinstance(p, str) or not p.startswith("/"):
        return None
    return base + p.rstrip("/")


# ------------------------------------------------------------------ fs 桩
fs = lua.table()
fs["access"] = lambda p: bool(real(p)) and os.path.exists(real(p))


def _stat(p, what):
    rp = real(p)
    if not rp or not os.path.exists(rp):
        return None
    if what == "type":
        return "dir" if os.path.isdir(rp) else "reg"
    if what == "size":
        return os.path.getsize(rp) if os.path.isfile(rp) else 0
    if what == "mtime":
        return int(os.path.getmtime(rp))
    return None


def _readfile(p):
    rp = real(p)
    if rp and os.path.isfile(rp):
        with open(rp, encoding="utf-8") as f:
            return f.read()
    return None


def _writefile(p, data):
    rp = real(p)
    if not rp:
        return None, "outside"
    os.makedirs(os.path.dirname(rp), exist_ok=True)
    with open(rp, "w", encoding="utf-8", newline="") as f:
        f.write(data)
    return True


def _mkdirr(p):
    rp = real(p)
    if not rp:
        return True  # /etc、/var/run 等路由器路径，测试环境不创建
    os.makedirs(rp, exist_ok=True)
    return True


def _listdir(p):
    rp = real(p)
    if rp and os.path.isdir(rp):
        return lua.table_from(sorted(os.listdir(rp)))
    return lua.table()


chmod_calls = []
fs["stat"] = _stat
fs["readfile"] = _readfile
fs["writefile"] = _writefile
fs["mkdirr"] = _mkdirr
fs["mkdir"] = _mkdirr
def _chmod(p, m):
    # nixio 的 chmod 会把 mode 转成字符串按八进制解析：
    #   传数字 420 -> "420" -> 0420（r---w----），传 "644" -> 0644（正确）
    # 这里记录并校验调用者传的是合法八进制字面量形式
    chmod_calls.append((str(p), m))
    return True

fs["chmod"] = _chmod
fs["_listdir"] = _listdir

# ------------------------------------------------------------------ sys 桩
sysm = lua.table()
calls = []


def _call(cmd):
    calls.append(cmd)
    return 0


sysm["call"] = _call
sysm["exec"] = lambda cmd: ""

# ------------------------------------------------------------------ uci 桩
uci_vals = {"compose_root": ROOT}
ucim = lua.table()
ucim["get"] = lambda *a: uci_vals.get(a[-1])
ucim["get_bool"] = lambda *a: False
ucim["set"] = lambda *a: True
ucim["commit"] = lambda *a: True

uci_mod = lua.table()
uci_mod["cursor"] = lambda: ucim

lua.execute("""
local a, b, c = ...
_G.__fs, _G.__sys, _G.__uci = a, b, c
function _G.__fs.dir(path)
  local list = _G.__fs._listdir(path)
  local i = 0
  return function() i = i + 1; return list[i] end
end
package.preload['nixio'] = function() return { fs = _G.__fs } end
package.preload['nixio.fs'] = function() return _G.__fs end
package.preload['luci.sys'] = function() return _G.__sys end
package.preload['luci.model.uci'] = function() return _G.__uci end
io.popen = function(cmd)
  _G.__popen_cmd = cmd
  return { read = function() return '' end, close = function() return true end,
           lines = function() return function() return nil end end }
end
""", fs, sysm, uci_mod)

# 复制 luasrc 到本地（避免 UNC 路径问题），并映射 luci/ 命名空间
lua_src = base + "/lua/luci"
shutil.copytree(APP_SRC + "\\luasrc", lua_src)
lua.execute("package.path = %r .. ';' .. package.path"
            % ((base + "/lua").replace("/", os.sep) + os.sep + "?.lua"))

compose = lua.execute("return require 'luci.model.dockerman.compose'")
if isinstance(compose, tuple):
    compose = compose[0]

def two(fn, *a):
    r = fn(*a)
    if isinstance(r, tuple):
        return (r + (None, None))[:2]
    return (r, None)


ok_count = 0
fail_count = 0


def check(name, cond, extra=""):
    global ok_count, fail_count
    if cond:
        ok_count += 1
        print("  PASS  " + name)
    else:
        fail_count += 1
        print("  FAIL  " + name + ("  -> " + str(extra) if extra else ""))


print("\n== 路径与校验 ==")
check("root()", compose.root() == ROOT, compose.root())
check("norm_path 去尾斜杠", compose.norm_path(ROOT + "/") == ROOT)
check("norm_path 拒绝 ..", compose.norm_path("/root/../etc") is None)
check("norm_path 拒绝相对路径", compose.norm_path("root/abc") is None)
check("norm_path 拒绝特殊字符", compose.norm_path("/root/a;b") is None)
check("norm_path 拒绝空", compose.norm_path("") is None)
check("check_filename yml", compose.check_filename("docker-compose.yml") is not None)
check("check_filename .env", compose.check_filename(".env") is not None)
check("check_filename 拒绝 .sh", not compose.check_filename("run.sh"))
check("check_filename 拒绝路径穿越", not compose.check_filename("../../a.yml"))
check("project_name 小写化", compose.project_name(ROOT + "/MyApp") == "myapp",
      compose.project_name(ROOT + "/MyApp"))
check("job_key 稳定", compose.job_key("/a/b") == compose.job_key("/a/b"))
check("job_key 不同目录不同", compose.job_key("/a/b") != compose.job_key("/a/c"))

print("\n== 目录白名单 ==")
check("root 子目录允许", compose.is_allowed_dir(ROOT + "/immich") is True)
check("root 可写", compose.is_allowed_dir(ROOT) is True)
check("root 不可删除", compose.is_removable(ROOT) is False)
check("子目录可删除", compose.is_removable(ROOT + "/immich") is True)
check("白名单外目录禁止", compose.is_allowed_dir("/etc/ssl") is False)
check("白名单外不可删除", compose.is_removable("/etc/ssl") is False)
check("根目录禁止", compose.is_allowed_dir("/") is False)

print("\n== 项目扫描 ==")
projects = compose.list_all()
names = sorted([p["name"] for p in list(projects.values())])
check("扫描到 2 个项目", len(names) == 2, names)
check("项目名正确", names == ["alist", "immich"], names)
p0 = [p for p in list(projects.values()) if p["name"] == "immich"][0]
check("识别 docker-compose.yml", p0["file"] == "docker-compose.yml", p0["file"])
check("文件列表含 .env", len(list(p0["files"].values())) == 2,
      [f["name"] for f in list(p0["files"].values())])
check("默认状态 none", p0["status"]["state"] == "none", p0["status"]["state"])
check("目录为绝对路径", p0["dir"] == ROOT + "/immich", p0["dir"])

print("\n== compose 命令探测 ==")
info = compose.compose_info()
check("探测到 docker compose", info is not None and info["label"] == "docker compose", info)
check("默认文件名判断", compose.is_default_file("compose.yaml") is True)
check("非默认文件名判断", compose.is_default_file("myapp.yml") is False)

print("\n== 保存 / 读取 ==")
target = ROOT + "/newproj"
res, err = two(compose.save_file, target, "docker-compose.yml", "services:\n  x:\n    image: busybox\n")
check("保存新项目并自动建目录", res is True, err)
check("文件已写入", os.path.isfile(base + ROOT + "/newproj/docker-compose.yml"))
content, rerr = two(compose.read_file, target, "docker-compose.yml")
check("读取内容一致", content is not None and "busybox" in content, rerr)
bad, berr = two(compose.save_file, target, "run.sh", "echo")
check("拒绝非法文件名", bad is None, berr)
bad2, berr2 = two(compose.save_file, "/etc", "x.yml", "a: 1")
check("拒绝白名单外目录", bad2 is None, berr2)
bad3, berr3 = two(compose.save_file, target, "a.yml", "a\0b")
check("拒绝二进制内容", bad3 is None, berr3)

print("\n== 动作参数 ==")
args = list(compose.action_args("up", {}).values())
check("up 参数", args == ["up", "-d", "--remove-orphans"], args)
args2 = list(compose.action_args("down", {"volumes": True}).values())
check("down -v 参数", args2 == ["down", "--remove-orphans", "-v"], args2)
check("未知动作返回 nil", compose.action_args("rm -rf /", {}) is None)

print("\n== 后台任务命令 ==")
calls.clear()
key = compose.start_job(ROOT + "/immich", "up", "docker-compose.yml")
cmd = calls[-1] if calls else ""
check("返回 job key", key is not None, key)
check("通过 sh 调执行器", cmd.startswith("sh '/usr/libexec/dockerman/compose-job.sh'"), cmd)
check("带项目目录", ("'%s/immich'" % ROOT) in cmd, cmd)
check("默认文件名不传 -f", "'-f'" not in cmd, cmd)
check("包含 up -d", "'up' '-d'" in cmd, cmd)
check("后台执行", cmd.strip().endswith("&"), cmd)
check("重定向输出", ">/dev/null 2>&1" in cmd, cmd)

calls.clear()
compose.start_job(ROOT + "/alist", "build", "compose.yaml")
cmd2 = calls[-1] if calls else ""
check("默认文件名 compose.yaml 不传 -f", "'-f'" not in cmd2, cmd2)

calls.clear()
compose.start_job(ROOT + "/alist", "build", "myapp.yml")
cmd2b = calls[-1] if calls else ""
check("非默认文件名传 -f", "'-f'" in cmd2b and "myapp.yml" in cmd2b, cmd2b)

calls.clear()
compose.start_job(ROOT + "/immich", "down", "docker-compose.yml", {"volumes": True, "rmdir": True})
cmd3 = calls[-1] if calls else ""
check("清理带 -v", "'-v'" in cmd3, cmd3)
check("rmdir 标记 1", "'1' -- " in cmd3, cmd3)

calls.clear()
k, e = two(compose.start_job, ROOT + "/nope", "up", "docker-compose.yml")
check("目录不存在时报错", k is None and e is not None, e)

print("\n== 任务状态 ==")
st = compose.job_state(ROOT + "/immich")
check("无任务 running=false", st["running"] is False, st)
check("无任务 state=idle", st["state"] == "idle", st["state"])

print("\n== 目录与浏览 ==")
dirs = [d["path"] for d in list(compose.dirs().values())]
check("目录列表含根目录", ROOT in dirs, dirs)
check("目录列表含子目录", (ROOT + "/immich") in dirs, dirs)
b = compose.browse(ROOT)
check("browse 子目录数", len(list(b["dirs"].values())) >= 3, b["path"])
check("browse 可写", b["writable"] is True)
b2 = compose.browse("/")
check("根目录可浏览", b2["path"] == "/", b2["path"])
check("根目录不可写", b2["writable"] is False)

print("\n== 根目录外项目 ==")
out = "/srv/data/proj"
res2, err2 = two(compose.save_file, out, "docker-compose.yml", "services:\n  y:\n    image: alpine\n")
check("可保存到根目录外的 /srv", res2 is True, err2)
check("根目录外项目已注册", "/srv/data/proj" in list(compose.registry().values()),
      list(compose.registry().values()))
names2 = sorted([p["name"] for p in list(compose.list_all().values())])
check("列表包含根目录外项目", "proj" in names2, names2)

print("\n== 文件权限 ==")
check("save_file 调用过 chmod", len(chmod_calls) > 0, len(chmod_calls))
# 回归：曾写成 fs.chmod(path, 420)，nixio 会按八进制解析成 0420 -> r---w----
bad_mode = [(p, m) for p, m in chmod_calls if str(m) != "644"]
check("chmod 用八进制字面量 644（不是十进制 420）", not bad_mode, bad_mode[:2])

print("\n结果: %d 通过, %d 失败" % (ok_count, fail_count))
shutil.rmtree(base, ignore_errors=True)
sys.exit(1 if fail_count else 0)
