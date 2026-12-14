# Luci-app-dockerman

[![GitHub release (latest by date)](https://img.shields.io/github/v/release/lisaac/luci-app-dockerman?style=flat-square)](https://github.com/lisaac/luci-app-dockerman/releases)
[![GitHub stars](https://img.shields.io/github/stars/lisaac/luci-app-dockerman?style=flat-square)](https://github.com/lisaac/luci-app-dockerman/stargazers)
[![GitHub forks](https://img.shields.io/github/forks/lisaac/luci-app-dockerman?style=flat-square)](https://github.com/lisaac/luci-app-dockerman/network/members)
[![License](https://img.shields.io/github/license/lisaac/luci-app-dockerman?style=flat-square)](https://github.com/lisaac/luci-app-dockerman/blob/master/LICENSE)
[![Telegram Group](https://img.shields.io/badge/telegam-group-_?style=flat-square)](https://t.me/joinchat/G5mqjhrlU9S8TMkXeBmj0w)
<!-- ![GitHub All Releases](https://img.shields.io/github/downloads/lisaac/luci-app-dockerman/total?style=flat-square) -->

## Docker Manager for LuCI / 适用于 LuCI 的 Docker 管理插件
- 一个用于管理 Docker 容器、镜像、网络、存储卷的 Openwrt 插件
- 同时也适用于 [Openwrt-in-docker](https://github.com/lisaac/openwrt-in-docker) 或 [LuCI-in-docker](https://github.com/lisaac/luci-in-docker)
- [Download / 下载 ipk](https://github.com/lisaac/luci-app-dockerman/releases)

## Depends / 依赖
- [luci-lib-docker](https://github.com/lisaac/luci-lib-docker)
- dockerd (optional, since you can use it as a docker client)
- luci-lib-jsonc
- ttyd (optional, use for container console)
- docker (optional, use for container console)

## Compose / 编排（本分支新增）

在原有容器 / 镜像 / 网络 / 卷管理之外，新增了一个类似 fnOS 飞牛的 **Compose 编排** 页面：

- 在网页里直接编写 compose 脚本新建项目（可选保存位置、文件名、模板）
- 上传本地已有的 compose 脚本（支持多文件，如 `docker-compose.yml` + `.env`）到指定目录
- 项目卡片可执行：构建、启动、停止、重启、清理（可选删除数据卷）、删除（可选删除目录）
- 支持脚本在线修改、compose 语法校验、服务日志与构建/启动过程的实时输出

详细说明见 [applications/luci-app-dockerman/README-compose.md](applications/luci-app-dockerman/README-compose.md)。

依赖 `docker compose`（`opkg install docker-compose`）或 `docker-compose` 二进制，插件会自动检测。

无需源码编译的部署包在 `dist/` 目录：

```sh
# 方式 A：整包安装（推荐，含原版全部文件 + 编排功能）
scp -r dist/packages root@192.168.1.1:/tmp/
ssh root@192.168.1.1 sh /tmp/packages/install.sh     # 自动识别 apk / opkg

# 方式 B：只覆盖新增/修改的文件
scp -r dist/luci-app-dockerman-compose root@192.168.1.1:/tmp/
ssh root@192.168.1.1 sh /tmp/luci-app-dockerman-compose/install.sh
```

`dist/packages/` 里是两种原生包：`*.ipk`（opkg，21.02~24.10）与
`*.apk`（apk-tools v3，24.10+/25.x），由 `python tools/build_packages.py` 生成，
详见 [dist/packages/README.md](dist/packages/README.md)。

## Compile / 编译
```bash

#compile package only
make package/luci-lib-docker/compile v=99
make package/luci-app-dockerman/compile v=99

#compile
make menuconfig
#choose Utilities  ---> <*> docker....................................... Docker Community Edition
#choose Kernel features for Docker which you want
#choose LuCI ---> 3. Applications  ---> <*> luci-app-dockerman..... Docker Manager interface for LuCI ----> save
make V=99
```

## Screenshot / 截图
- Containers
![](https://raw.githubusercontent.com/lisaac/luci-app-dockerman/master/doc/containers.png)
- Container Info
![](https://raw.githubusercontent.com/lisaac/luci-app-dockerman/master/doc/container_info.png)
- Container Edit
![](https://raw.githubusercontent.com/lisaac/luci-app-dockerman/master/doc/container_edit.png)
- Container Stats
![](https://raw.githubusercontent.com/lisaac/luci-app-dockerman/master/doc/container_stats.png)
- Container Logs
![](https://raw.githubusercontent.com/lisaac/luci-app-dockerman/master/doc/container_logs.png)
- New Container
![](https://raw.githubusercontent.com/lisaac/luci-app-dockerman/master/doc/new_container.png)
- Images
![](https://raw.githubusercontent.com/lisaac/luci-app-dockerman/master/doc/images.png)
- Networks
![](https://raw.githubusercontent.com/lisaac/luci-app-dockerman/master/doc/networks.png)
- New Network
![](https://raw.githubusercontent.com/lisaac/luci-app-dockerman/master/doc/new_network.png)

## Thanks / 谢致
- Chinese translation by [401626436](https://www.right.com.cn/forum/space-uid-382335.html)