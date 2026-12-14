#!/bin/sh
# ---------------------------------------------------------------
# luci-app-dockerman（含 Docker Compose 编排）安装脚本
#
# 用法（在路由器上执行，root）：
#   scp -r packages root@192.168.1.1:/tmp/
#   ssh root@192.168.1.1 sh /tmp/packages/install.sh
#
# 脚本会自动判断系统用的是 apk 还是 opkg，并安装对应格式的包。
# ---------------------------------------------------------------

DIR=$(cd "$(dirname "$0")" && pwd)

# 目录里若残留多个版本，按文件名（含 YYYY.MM.DD）排序取最新的一个
IPK=$(ls -1 "$DIR"/*.ipk 2>/dev/null | sort | tail -n 1)
APK=$(ls -1 "$DIR"/*.apk 2>/dev/null | sort | tail -n 1)

# 安装前自检：OpenWrt 的 .ipk 是 gzip 压缩的 tar（内部再套 data/control.tar.gz），
# 不是 Debian 的 ar 容器。头部不对的话 opkg 会报 “Malformed package file”。
magic() {
	head -c "$2" "$1" 2>/dev/null | od -An -tx1 | tr -d ' \n'
}

echo "== 系统信息 =="
[ -f /etc/openwrt_release ] && . /etc/openwrt_release 2>/dev/null
echo "  发行版 : ${DISTRIB_DESCRIPTION:-未知}"
echo "  架构   : $(uname -m)"

if command -v apk >/dev/null 2>&1; then
	PKGMGR=apk
elif command -v opkg >/dev/null 2>&1; then
	PKGMGR=opkg
else
	echo "!! 未找到 apk / opkg，无法安装" >&2
	exit 1
fi
echo "  包管理 : $PKGMGR"

# compose 命令检查
if command -v docker >/dev/null 2>&1; then
	if docker compose version >/dev/null 2>&1; then
		echo "  compose: docker compose（内置）"
	elif command -v docker-compose >/dev/null 2>&1; then
		echo "  compose: docker-compose"
	else
		echo "  compose: 未安装 —— 需要 opkg/apk 安装 docker-compose，"
		echo "           或在「Docker → 配置 → Compose 命令」里填写自定义命令"
	fi
fi

echo
if [ "$PKGMGR" = apk ]; then
	[ -n "$APK" ] || { echo "!! 目录里没有 .apk 文件" >&2; exit 1; }
	if [ "$(magic "$APK" 3)" != "414442" ]; then
		echo "!! $APK 不是有效的 apk 包（应以前 3 字节 \"ADB\" 开头）" >&2
		exit 1
	fi
	echo "== 安装 $APK =="
	apk add --allow-untrusted --force-overwrite "$APK" || {
		echo "!! 安装失败。若提示已安装同版本，可先卸载再装：" >&2
		echo "   apk del luci-app-dockerman && sh $0" >&2
		exit 1
	}
else
	[ -n "$IPK" ] || { echo "!! 目录里没有 .ipk 文件" >&2; exit 1; }
	if [ "$(magic "$IPK" 4)" != "1f8b0800" ]; then
		echo "!! $IPK 不是有效的 OpenWrt IPK（头部不是 gzip）" >&2
		echo "   注意：OpenWrt 的 ipk 不是 Debian 的 ar 包（不能以 \"!<arch>\" 开头）" >&2
		exit 1
	fi
	echo "== 安装 $IPK =="
	opkg install "$IPK" || \
	opkg install --force-reinstall "$IPK" || \
	opkg install --force-downgrade --force-overwrite "$IPK" || {
		echo "!! 安装失败。常见原因与处理：" >&2
		echo "   - 文件冲突：opkg install --force-overwrite $IPK" >&2
		echo "   - 依赖缺失：opkg update && opkg install luci-compat luci-lib-jsonc luci-lib-ip docker dockerd ttyd" >&2
		exit 1
	}
fi

echo
echo "== 收尾 =="
# 旧版本（CRLF 导致的）安装时 postinst 失败，uci-defaults 可能从未执行成功；
# 这里补跑一次，确保 dockerd.dockerman 段存在，否则界面会取不到配置。
if [ -x /etc/uci-defaults/luci-app-dockerman ]; then
	if ! uci -q get dockerd.dockerman >/dev/null 2>&1; then
		echo "  补执行 uci-defaults ..."
		sh /etc/uci-defaults/luci-app-dockerman || true
	fi
fi
if uci -q get dockerd.dockerman >/dev/null 2>&1; then
	echo "  配置段 dockerd.dockerman: OK"
else
	echo "  !! 配置段 dockerd.dockerman 缺失，请手动执行：" >&2
	echo "     sh /etc/uci-defaults/luci-app-dockerman" >&2
fi

# luci.docker 模块：缺失会让整个 LuCI 后台打不开（menu_json 阶段 require 失败）
if [ -f /usr/lib/lua/luci/docker.lua ] || [ -f /usr/lib/lua/luci/dockerman/docker.lua ]; then
	echo "  luci.docker 模块: OK"
else
	echo "  !! 缺少 luci.docker 模块，LuCI 后台可能整体报 module 'luci.docker' not found" >&2
	echo "     请安装 luci-lib-docker 或改用 2026.11.18-r3 及以后的安装包" >&2
fi

rm -rf /tmp/luci-indexcache /tmp/luci-modulecache/* 2>/dev/null
/etc/init.d/rpcd reload 2>/dev/null || /etc/init.d/rpcd restart 2>/dev/null
/etc/init.d/uhttpd reload 2>/dev/null || /etc/init.d/uhttpd restart 2>/dev/null

echo "完成。"
echo "打开 LuCI → Docker → 「Compose 编排」即可使用；"
echo "首次进入请在「配置」页确认 Compose 根目录（默认 /root/docker-compose）。"
