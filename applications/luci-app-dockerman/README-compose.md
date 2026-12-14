# Docker Compose 编排（luci-app-dockerman 扩展）

在 luci-app-dockerman 里新增一个类似 fnOS / 飞牛的「编排」页面：可视化地创建、上传、构建、启动、停止、清理、删除 compose 项目，并实时查看日志。

## 一、功能

| 功能 | 说明 |
| --- | --- |
| 新建编排 | 在页面里直接输入 / 粘贴 compose 脚本，选择保存位置与文件名，保存（可选立即构建并启动） |
| 上传脚本 | 选择本地已有的 `docker-compose.yml`、`compose.yaml`、`.env` 等文件（支持多选），上传到指定目录 |
| 项目列表 | 卡片式展示每个项目的运行状态（运行中 / 部分运行 / 已停止 / 未创建）、容器与镜像、compose 文件 |
| 构建 | `docker compose build` |
| 启动 / 停止 | `up -d --remove-orphans` / `stop` |
| 重启 | `docker compose restart` |
| 清理 | `down --remove-orphans`，可选 `-v` 同时删除数据卷 |
| 删除 | 移除容器 + 可选删除项目目录与脚本文件 |
| 修改 | 独立编辑器页面，支持语法校验、保存、保存并启动 |
| 日志 | 抽屉式面板：服务日志（`compose logs`，可自动刷新）与操作日志（构建/启动过程的实时输出） |

## 二、依赖

- 已安装并运行的 Docker（`docker` / `dockerd`）
- Compose 命令二选一：
  - `docker compose`（Docker Compose v2 插件），OpenWrt 上对应软件包 `docker-compose`
  - `docker-compose`（独立二进制）

安装 v2 插件（推荐）：

```sh
opkg update
opkg install docker-compose
```

页面顶部会提示是否检测到 compose 命令；也可以在「设置」里手动指定调用方式。

## 三、使用

1. 进入 **Docker → Compose 编排**
2. **新建编排**：填项目名称 → 选保存位置 → 选文件名 → 输入脚本（自带 Nginx / MySQL / Redis / PostgreSQL / AList 等模板）→ 保存
3. 项目卡片上直接操作：启动 / 停止 / 重启 / 构建 / 清理 / 日志 / 编辑 / 删除

### 保存位置

- 默认根目录：`/root/docker-compose`（可在 **Docker → 设置 → Compose 根目录** 修改）
- 下拉框会列出：Compose 根目录及其子目录、已注册的项目目录、`/root`、`/opt`、`/srv`、`/data`、`/usr/local`、`/etc/docker`、`/mnt` 下的挂载点
- 选择「自定义目录…」可手动输入，或点「浏览…」在页面内逐级选择
- 保存在根目录之外的项目会自动登记到 `/etc/dockerman-compose.dirs`，依然会出现在列表里

### 目录结构

```
/root/docker-compose/
├── immich/
│   ├── docker-compose.yml
│   └── .env
└── alist/
    └── compose.yaml
```

每个子目录视为一个项目；目录内若没有 compose 文件则忽略。

## 四、配置项

**Docker → 设置 → DockerMan** 中新增：

| 选项 | 默认值 | 说明 |
| --- | --- | --- |
| Compose 根目录 | `/root/docker-compose` | 新建 / 上传项目的默认保存位置 |
| Compose 命令 | 自动检测 | 自动检测 / `docker compose` / `docker-compose` |

## 五、实现说明

新增文件：

```
luasrc/model/dockerman/compose.lua            # 项目扫描、状态、文件读写、任务调度（核心模块）
luasrc/controller/dockerman.lua               # 新增菜单与 compose_api 接口（追加）
luasrc/view/dockerman/compose.htm             # 卡片列表页 + 新建/上传/删除/浏览弹窗 + 日志抽屉
luasrc/view/dockerman/compose_edit.htm        # 脚本编辑器
htdocs/luci-static/resources/dockerman/compose.css
htdocs/luci-static/resources/dockerman/compose.js
root/usr/libexec/dockerman/compose-job.sh     # 后台任务执行器（写日志 + 状态文件）
```

接口（`/cgi-bin/luci/admin/docker/compose_api?cmd=...`）：

| cmd | 方法 | 说明 |
| --- | --- | --- |
| `list` | GET | 项目列表 + compose / docker 检测结果 |
| `dirs` | GET | 保存位置候选目录 |
| `browse` | GET | 目录浏览（`path`） |
| `read` | GET | 读取脚本内容（`dir`、`file`） |
| `save` | POST | 保存脚本（`dir`、`file`、`content`、`start`） |
| `upload` | POST | 上传文件（multipart：`dir`、`name`、`start`、文件） |
| `action` | POST | 执行动作（`dir`、`action`、`file`、`volumes`） |
| `job` | GET | 增量读取任务日志（`dir`、`offset`） |
| `logs` | GET | 服务日志（`dir`、`file`、`tail`） |
| `check` | POST | compose 语法校验 |
| `delete` | POST | 删除项目（`dir`、`rmdir`、`volumes`） |

后台任务机制：所有耗时操作都在 `compose-job.sh` 中后台执行，输出写入 `/var/run/dockerman-compose/<项目key>.log`，状态写入 `.status`（`running/done/failed` + pid/退出码 + 动作 + 时间）；前端按偏移量轮询 `cmd=job` 增量拉取，避免长时间阻塞 HTTP 请求。

安全措施：

- 动作白名单（只允许 `up/build/pull/start/stop/restart/down`）
- 文件名白名单（只允许 `字母数字 . _ -`，且必须是 `.yml/.yaml/.env`）
- 路径校验：必须是绝对路径、禁止 `..`、必须落在允许的根目录内
- 删除目录前校验：不能是白名单根目录本身
- 所有 shell 参数统一单引号转义

## 六、已知限制

- 项目名由目录名推导（compose 的规则），因此项目目录名建议使用小写英文；中文目录名会被 compose 拒绝启动
- 远程 Docker 端点（`remote_endpoint`）下可以执行 compose，但 compose 文件仍保存在路由器本地
- 已有项目若手动指定过 `-p 其他名字` 启动，页面会按「工作目录」标签匹配容器；再次从页面启动时使用 compose 默认项目名
- 修改 compose 脚本后需要重新「启动」（`up -d`）才会生效

## 七、开发与测试

仓库根目录下的 `tests/` 提供了三套不需要路由器的自动化测试：

```sh
# 1) 后端模块单元测试（用嵌入式 Lua 运行时 + 桩掉 nixio/luci）
python tests/test_compose_module.py

# 2) 列表页 / 编辑器页前端冒烟测试（jsdom）
npm i jsdom        # 仅首次
node tests/frontend-smoke.js
node tests/frontend-edit-smoke.js

# 3) 生成静态预览页 dist/preview-compose.html（内嵌模拟数据，可直接用浏览器打开）
python tests/build_preview.py

# 4) 重新打部署包 dist/luci-app-dockerman-compose.tar.gz
python tests/build_dist.py

# 5) 生成 IPK / APK 安装包（dist/packages/）
python tools/build_packages.py

# 6) apk 格式实现的回环验证（用真实 OpenWrt 官方包重建再比对）
python tests/test_apk_roundtrip.py <某个官方.apk>
```

## 八、打包成 IPK / APK

`tools/build_packages.py` 会把 `applications/luci-app-dockerman` 按 luci.mk 的安装规则
（`luasrc→/usr/lib/lua/luci`、`htdocs→/www`、`root→/`）收集成文件树，然后分别写出：

- `dist/packages/luci-app-dockerman_<ver>_all.ipk` —— ar + control.tar.gz + data.tar.gz（opkg）
- `dist/packages/luci-app-dockerman-<ver>.apk` —— apk-tools v3 的 ADB 容器（apk）

APK 不是 tar.gz 拼接，而是「`ADB` + 压缩标识 + deflate 流」，内部为自描述的 ADB 对象池：

```
ADBd | raw-deflate(
  "ADB." + schema("pckg")
  块0  type=0 : adb_hdr + 对象池（pkg→info/paths/scripts、dir→file→acl、dep…）
  块1+ type=2 : 每个文件的数据块，头 8 字节是 path_idx/file_idx
)
```

`tools/adbpkg.py` 是这套格式的读写实现（字段顺序取自 apk-tools 的 `apk_adb.c`，
写入规则取自 `adb.c` / `app_mkpkg.c`）。为避免「自己写的自己读」式的假通过，
`tests/test_apk_roundtrip.py` 会下载真实 OpenWrt 官方包 → 拆解 → 用我们的写入器重建 →
再解析比对（元数据、文件清单、权限、sha256、DATA 块内容、hashes 自校验），
4 个官方包共 48 项检查全部通过。

```sh
python tools/build_packages.py                 # 版本默认取构建日期，如 2026.11.18-r1
python tools/build_packages.py --version 0.5.27-r1
SOURCE_DATE_EPOCH=1700000000 python tools/build_packages.py   # 可复现构建
```


