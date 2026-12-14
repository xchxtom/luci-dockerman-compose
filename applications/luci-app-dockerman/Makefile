include $(TOPDIR)/rules.mk

LUCI_TITLE:=LuCI Support for docker
# 注：上游依赖 luci-lib-docker（提供 /usr/lib/lua/luci/docker.lua）。该包在部分固件与
# 新版 feed 中已不再收录，缺失时 LuCI 构建菜单会 require 失败导致整个后台打不开。
# 本包已自带兜底副本（root/usr/lib/lua/luci/dockerman/docker.lua，来源 luci-lib-docker
# v0.3.4），model/docker.lua 会优先用系统的 luci.docker、缺失时回退到自带副本，
# 因此这里不再强制依赖 luci-lib-docker，改为依赖它所需的 luci-lib-jsonc。
LUCI_DEPENDS:=@(aarch64||arm||x86_64) \
	+luci-compat \
	+luci-lib-jsonc \
	+luci-lib-ip \
	+docker \
	+dockerd \
	+ttyd
LUCI_PKGARCH:=all

PKG_LICENSE:=AGPL-3.0
PKG_MAINTAINER:=lisaac <lisaac.cn@gmail.com> \
		Florian Eckert <fe@dev.tdt.de>

PKG_VERSION:=v0.5.26

include $(TOPDIR)/feeds/luci/luci.mk

# call BuildPackage - OpenWrt buildroot signature
