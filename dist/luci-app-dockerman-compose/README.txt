luci-app-dockerman / Docker Compose 编排扩展
=============================================

本目录是可直接部署到路由器的文件包（只包含本次新增 / 修改的文件）。

安装
----
方式一（推荐，在路由器上执行）：

    scp -r luci-app-dockerman-compose root@192.168.1.1:/tmp/
    ssh root@192.168.1.1 sh /tmp/luci-app-dockerman-compose/install.sh

方式二（手动复制）：

    cd luci-app-dockerman-compose && cp -a files/. /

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
