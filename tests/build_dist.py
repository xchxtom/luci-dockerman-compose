"""把新增 / 修改的文件打包成可直接拷贝到路由器的文件包。

    python tests/build_dist.py

产物：
    dist/luci-app-dockerman-compose/        展开后的目录（含 install.sh、README.txt）
    dist/luci-app-dockerman-compose.tar.gz  打包文件
"""
import os
import io
import shutil
import tarfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP = os.path.join(ROOT, "applications", "luci-app-dockerman")
OUT = os.path.join(ROOT, "dist")
NAME = "luci-app-dockerman-compose"
PKG = os.path.join(OUT, NAME)
TGZ = os.path.join(OUT, NAME + ".tar.gz")

# (源码相对路径, 路由器上的绝对路径)
MAP = [
    ("luasrc/controller/dockerman.lua", "usr/lib/lua/luci/controller/dockerman.lua"),
    ("luasrc/model/dockerman/compose.lua", "usr/lib/lua/luci/model/dockerman/compose.lua"),
    ("luasrc/model/cbi/dockerman/configuration.lua", "usr/lib/lua/luci/model/cbi/dockerman/configuration.lua"),
    ("luasrc/view/dockerman/compose.htm", "usr/lib/lua/luci/view/dockerman/compose.htm"),
    ("luasrc/view/dockerman/compose_edit.htm", "usr/lib/lua/luci/view/dockerman/compose_edit.htm"),
    ("htdocs/luci-static/resources/dockerman/compose.css", "www/luci-static/resources/dockerman/compose.css"),
    ("htdocs/luci-static/resources/dockerman/compose.js", "www/luci-static/resources/dockerman/compose.js"),
    ("root/usr/libexec/dockerman/compose-job.sh", "usr/libexec/dockerman/compose-job.sh"),
]

INSTALL = """#!/bin/sh
# ---------------------------------------------------------------------------
# luci-app-dockerman 「Compose 编排」扩展 —— 一键安装脚本
#
# 在路由器上执行（需要先安装好 luci-app-dockerman、docker、docker-compose）：
#   scp -r {name} root@192.168.1.1:/tmp/
#   ssh root@192.168.1.1 sh /tmp/{name}/install.sh
# ---------------------------------------------------------------------------
set -e

DIR="$(cd "$(dirname "$0")" && pwd)"
TS="$(date +%Y%m%d-%H%M%S)"
BK="/tmp/dockerman-compose-backup-$TS"

if [ ! -d "$DIR/files" ]; then
	echo "错误：找不到 files 目录，请在解压后的目录中运行本脚本" >&2
	exit 1
fi

echo "==> 备份将被覆盖的原文件到 $BK"
mkdir -p "$BK"
for f in \\
	usr/lib/lua/luci/controller/dockerman.lua \\
	usr/lib/lua/luci/model/cbi/dockerman/configuration.lua
do
	if [ -f "/$f" ]; then
		mkdir -p "$BK/$(dirname "$f")"
		cp -p "/$f" "$BK/$f"
	fi
done

echo "==> 复制文件"
cd "$DIR/files"
find . -type f | while read -r f; do
	t="/${{f#./}}"
	mkdir -p "$(dirname "$t")"
	cp -f "$f" "$t"
done

chmod 0755 /usr/libexec/dockerman/compose-job.sh 2>/dev/null || true

echo "==> 清理 LuCI 缓存"
rm -rf /tmp/luci-indexcache /tmp/luci-indexcache.* /tmp/luci-modulecache 2>/dev/null || true

echo ""
echo "==> 安装完成"
echo "    1. 刷新浏览器，进入「Docker -> Compose 编排」"
echo "    2. 若提示未检测到 compose 命令，请执行: opkg update && opkg install docker-compose"
echo "    3. 回滚本次安装: cp -a $BK/usr /"
""".replace("{name}", NAME)

README = """luci-app-dockerman / Docker Compose 编排扩展
=============================================

本目录是可直接部署到路由器的文件包（只包含本次新增 / 修改的文件）。

安装
----
方式一（推荐，在路由器上执行）：

    scp -r {name} root@192.168.1.1:/tmp/
    ssh root@192.168.1.1 sh /tmp/{name}/install.sh

方式二（手动复制）：

    cd {name} && cp -a files/. /

安装后刷新浏览器，菜单中会出现「Docker -> Compose 编排」。

依赖
----
    opkg update
    opkg install docker-compose      # 提供 docker compose 命令
    # 或使用独立的 docker-compose 二进制

文件清单
--------
    files/usr/lib/lua/luci/controller/dockerman.lua               修改：新增菜单与 compose_api
    files/usr/lib/lua/luci/model/dockerman/compose.lua            新增：核心模块
    files/usr/lib/lua/luci/model/cbi/dockerman/configuration.lua  修改：新增 compose 配置项
    files/usr/lib/lua/luci/view/dockerman/compose.htm             新增：列表页
    files/usr/lib/lua/luci/view/dockerman/compose_edit.htm        新增：编辑器
    files/www/luci-static/resources/dockerman/compose.css         新增：样式
    files/www/luci-static/resources/dockerman/compose.js          新增：前端逻辑
    files/usr/libexec/dockerman/compose-job.sh                    新增：后台任务执行器

说明
----
- 覆盖式安装，install.sh 会先把原文件备份到 /tmp/dockerman-compose-backup-*
- 从源码编译固件时无需本目录，直接使用 applications/luci-app-dockerman 源码
""".replace("{name}", NAME)


def main():
    os.makedirs(PKG, exist_ok=True)

    for rel, dest in MAP:
        dst = os.path.join(PKG, "files", dest.replace("/", os.sep))
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy(os.path.join(APP, rel), dst)

    with io.open(os.path.join(PKG, "install.sh"), "w", encoding="utf-8", newline="\n") as f:
        f.write(INSTALL)
    with io.open(os.path.join(PKG, "README.txt"), "w", encoding="utf-8", newline="\n") as f:
        f.write(README)

    def mode_for(f):
        return 0o755 if f.endswith(("install.sh", "compose-job.sh")) else 0o644

    with tarfile.open(TGZ, "w:gz") as tf:
        for root, dirs, files in os.walk(PKG):
            dirs.sort()
            files.sort()
            for d in dirs:
                p = os.path.join(root, d)
                ti = tarfile.TarInfo(os.path.relpath(p, OUT).replace(os.sep, "/"))
                ti.type = tarfile.DIRTYPE
                ti.mode = 0o755
                ti.uid = ti.gid = 0
                ti.uname = ti.gname = "root"
                ti.mtime = int(time.time())
                tf.addfile(ti)
            for f in files:
                p = os.path.join(root, f)
                data = open(p, "rb").read()
                ti = tarfile.TarInfo(os.path.relpath(p, OUT).replace(os.sep, "/"))
                ti.size = len(data)
                ti.mode = mode_for(f)
                ti.uid = ti.gid = 0
                ti.uname = ti.gname = "root"
                ti.mtime = int(time.time())
                tf.addfile(ti, io.BytesIO(data))

    print("已生成：")
    print("  " + PKG)
    print("  %s (%d bytes)" % (TGZ, os.path.getsize(TGZ)))


if __name__ == "__main__":
    main()
