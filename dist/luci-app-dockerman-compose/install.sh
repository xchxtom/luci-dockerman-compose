#!/bin/sh
# ---------------------------------------------------------------------------
# luci-app-dockerman 「Compose 编排」扩展 —— 一键安装脚本
#
# 在路由器上执行（需要先安装好 luci-app-dockerman、docker、docker-compose）：
#   scp -r luci-app-dockerman-compose root@192.168.1.1:/tmp/
#   ssh root@192.168.1.1 sh /tmp/luci-app-dockerman-compose/install.sh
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
for f in \
	usr/lib/lua/luci/controller/dockerman.lua \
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
