# luci-app-dockerman（含 Compose 编排）安装包

本次构建把 `applications/luci-app-dockerman` 的全部源码（原版功能 + 新增的 Compose 编排）
打成了两种 OpenWrt 原生安装包，按目标系统的包管理器二选一即可。

| 文件 | 适用系统 | 包管理器 |
| --- | --- | --- |
| `luci-app-dockerman_2026.11.18-r7_all.ipk` | OpenWrt 21.02 / 22.03 / 23.05 / 24.10，ImmortalWrt 等 | `opkg` |
| `luci-app-dockerman-2026.11.18-r7.apk` | OpenWrt 24.10（apk 版）/ 25.x / snapshot，ImmortalWrt 24.10+ | `apk` |

- 版本号用构建日期 `2026.11.18-r7`：比官方 feed 里的 `0.5.26-r*`、`26.318.x~xxxx` 都大，
  所以是正常的「升级」，不会被包管理器判成降级而拒绝安装。
- 包内容：46 个文件 / 307 KB（`usr/lib/lua/luci/**`、`www/luci-static/**`、`/etc/init.d`、
  `/etc/uci-defaults`、`/usr/libexec/dockerman/compose-job.sh`、rpcd ACL）。
  **apk 包额外带 1 个 `/lib/apk/packages/luci-app-dockerman.list`**——这是 OpenWrt apk 的
  文件清单，`default_postinst` 靠它决定要不要跑 uci-defaults，绝不能省（见第 6 节）。
- 依赖：`luci-compat, luci-lib-jsonc, luci-lib-ip, docker, dockerd, ttyd`。
  上游 Makefile 还依赖 `luci-lib-docker`（提供 `luci.docker` 模块），该包在部分固件与
  新版 feed 中已不再收录；本包**自带兜底副本**（`luci.dockerman.docker`，来源
  luci-lib-docker v0.3.4），系统装有 luci-lib-docker 时优先用系统的，因此不再强制依赖它。

## 一、安装

### 方式 1：一键脚本（推荐）

```sh
# 在电脑上
scp -r dist/packages root@192.168.1.1:/tmp/

# 在路由器上
ssh root@192.168.1.1 sh /tmp/packages/install.sh
```

脚本会打印发行版/架构、自动识别 `apk` 或 `opkg`、检查 `docker compose` 是否可用，
安装完后清理 LuCI 缓存并 reload rpcd / uhttpd。

### 方式 2：手动

```sh
# opkg 系统
opkg install /tmp/packages/luci-app-dockerman_2026.11.18-r7_all.ipk

# apk 系统（本地自建包没有签名，必须 --allow-untrusted）
apk add --allow-untrusted /tmp/packages/luci-app-dockerman-2026.11.18-r7.apk
```

LuCI 里也可以：**系统 → 软件包 → 上传软件包**（apk 系统需允许未签名）。

### 方式 3：编进固件

把 `applications/luci-app-dockerman` 放进 `package/` 或 feeds，`make menuconfig` 选
`LuCI → Applications → luci-app-dockerman` 即可，无需用本目录的安装包。

## 二、安装后

1. 打开 **LuCI → Docker**，侧边栏会出现新菜单 **「Compose 编排」**。
2. 首次进入先看 **「配置」** 页：
   - **Compose 根目录**：默认 `/root/docker-compose`，每个子目录算一个项目；
   - **Compose 命令**：`自动检测` / `docker compose` / `docker-compose`。
3. 点「＋ 新建编排」写脚本（有 Nginx / MySQL / Redis / PostgreSQL / AList 模板），
   或「↑ 上传脚本」把现成的 `docker-compose.yml`、`.env` 传上去。

> 需要 `docker compose` 或 `docker-compose` 命令。若都没有：
> `opkg install docker-compose` / `apk add docker-compose`。

## 三、卸载

```sh
opkg remove luci-app-dockerman     # 或 apk del luci-app-dockerman
```

卸载只删程序文件，`/root/docker-compose` 下的项目与容器保留；
不再需要时手动 `docker compose down` 后删除目录即可。

## 四、注意事项

- **Lua 版 vs ucode 版**：本包是 luci-app-dockerman 的 **Lua/CBI 分支**（依赖 `luci-compat`）。
  OpenWrt snapshot 自带的 `luci-app-dockerman` 已被上游重写成 ucode/JS 版，两者是不同的包：
  在 snapshot 上安装会替换掉 ucode 版（旧文件由包管理器在升级时清理），
  想要原来的 ucode 版请 `apk del luci-app-dockerman && apk add luci-app-dockerman` 装回官方源版本。
- **未签名**：`apk` 包没有私钥签名，只能用 `--allow-untrusted` 安装；
  `opkg` 包本身不校验签名，直接装即可。
- **翻译**：包里没有编 `.lmo`（需要 luci 的 `po2lmo`），原有中文翻译文件不会被删除；
  Compose 页面本身的文案是直接写在模板/JS 里的，不受影响。
- **构建可复现**：设置 `SOURCE_DATE_EPOCH` 后重新运行 `python tools/build_packages.py`
  可得到字节一致的包。

## 五、校验

```sh
sha256sum -c SHA256SUMS
```

包内校验：`tools/build_packages.py` 在生成时会自动回读并核对
（IPK 解包逐文件比对内容+权限；APK 逐文件比对 sha256/DATA 块），
另外 `tests/test_apk_roundtrip.py` 用 4 个真实 OpenWrt 官方包做了 48 项回环验证。

换行符防回归：`python tests/test_package_eol.py`（22 项）会检查源码树与两个包内
所有脚本/模板是否残留 `\r`，`python tools/normalize_eol.py --check` 可单独做体检。

apk 生态兼容性：`python tests/test_apk_compat.py`（29 项）检查描述是否单行、
是否自带 `/lib/apk/packages/*.list`、清单条目是否与包内文件一致。

### 实机验证记录（`2026.11.18-r7`）

| 设备 | 系统 / 包管理器 | 安装命令 | 结果 |
| --- | --- | --- | --- |
| 192.168.50.169 | iStoreOS 24.10.8（OpenWrt 24.10）/ `opkg` | `opkg install --force-reinstall` | ✅ 9 个页面全 200，Compose 全流程通过 |
| 192.168.50.113 | iStoreOS 25.12.6（OpenWrt 25.12，ucode LuCI）/ `apk` 3.0.5 | `apk add --allow-untrusted` | ✅ 覆盖原 ucode 版，页面全 200，容器起停正常 |

两点实机结论：
1. **Lua/CBI 版在 25.12 的 ucode LuCI 上可用**（依赖 `luci-compat`），菜单、CBI 表单、
   `compose.htm` 模板都正常渲染。
2. 升级会**自动清掉**原 ucode 版的文件（`usr/share/ucode/luci/controller/docker.uc`、
   `www/luci-static/resources/view/dockerman/*.js`、`menu.d/luci-app-dockerman.json`），
   不会出现两个 Docker 菜单。回滚办法见文末。

## 六、安装报错排查

### apk 系统：装完 `apk list` 报 `v2 database format error`（包管理整体瘫痪）

**这是最危险的一种故障，已在 `2026.11.18-r5` 修复。**

apk-tools 3.x 安装时会把包的 `description` 原样写进 `/lib/apk/db/installed`。
早期版本的描述是多行的，写进去之后 **apk 自己的 v2 解析器读不回来**，
于是之后任何 `apk` / `opkg` 命令都报：

```
ERROR: Unable to read database: v2 database format error
ERROR: Failed to open apk database: v2 database format error
```

设备上的包管理等于废了（Web 里的「软件包」页也打不开）。

**急救**（只需把描述压成一行，别动其他内容）：

```sh
B=/lib/apk/db/installed
cp $B /root/installed.bak
START=$(grep -n '^P:luci-app-dockerman$' $B | cut -d: -f1)
T=$(awk -v s=$START 'NR>=s && /^T:/ {print NR; exit}' $B)
# 数一下 T 后面有几行续行（以空格开头）
c=0; n=$((T+1)); while :; do case "$(sed -n "${n}p" $B)" in " "*) c=$((c+1)); n=$((n+1));; *) break;; esac; done
awk -v t=$T -v c=$c 'NR==t {print "T:luci-app-dockerman"; next} NR>t && NR<=t+c {next} {print}' $B > /tmp/db.fixed
cp /tmp/db.fixed $B
apk info -e luci-app-dockerman && echo 恢复成功
```

根治：`tools/build_packages.py` 现在强制描述单行，并在 `verify_apk()` 里断言
所有元数据字段都不含 `\n`/`\r`，再犯会直接打包失败。

### apk 系统：装完 `/etc/config/dockerd` 里没有 `dockerman` 配置段

**已在 `2026.11.18-r6` 修复。**

`/lib/functions.sh` 的 `default_postinst` 用 `/lib/apk/packages/<包名>.list`
判断这个包有没有 `/etc/uci-defaults/`、`/usr/share/rpcd/acl.d/`、`/usr/lib/lua/luci/`，
据此决定要不要跑初始化脚本、reload rpcd、清 LuCI 缓存。

apk 包若不自带这个 `.list`，`grep` 读不到清单，**整个 postinst 静默什么都不做**：
uci-defaults 不执行 → 配置段缺失 → 页面上 socket_path 之类全取默认值甚至报错。

急救：手动跑一次初始化脚本即可

```sh
sh /etc/uci-defaults/luci-app-dockerman
```

根治：打包时自动生成 `/lib/apk/packages/luci-app-dockerman.list`（清单里含
`/etc/uci-defaults/luci-app-dockerman` 等绝对路径），并加了回归测试
`tests/test_apk_compat.py`。

### `/etc/uci-defaults/luci-app-dockerman: line 2: : not found` + `can't open '/lib/functions.sh'`

完整报错形如：

```
Configuring luci-app-dockerman.
//usr/lib/opkg/info/luci-app-dockerman.postinst: /etc/uci-defaults/luci-app-dockerman: line 2: : not found
//usr/lib/opkg/info/luci-app-dockerman.postinst: .: line 3: can't open '/lib/functions.sh
': No such file or directory
/bin/sh: can't open '/etc/rc.common
': No such file or directory
```

**含义**：脚本文件被保存成了 Windows 换行（CRLF）。Linux 下每行结尾多了一个 `\r`：

- 第 1 行 shebang 变成 `#!/bin/sh\r`，内核按字面去找解释器 `/bin/sh\r`，那个文件不存在，
  于是报 `line 2: : not found`（解释器名成了空）；
- `. /lib/functions.sh\r` 里的 `\r` 成了文件名的一部分，错误信息里 `'/lib/functions.sh` 后面
  那个换行就是 `\r` 被显示出来的样子 —— 所以看起来像文件名带了个空行；
- `can't open '/etc/rc.common'` 同理，`/etc/rc.common\r` 并不存在。

**注意**：这**不是**缺文件，也不是缺依赖。`/lib/functions.sh`、`/etc/rc.common` 在系统里是好的。
后果是 postinst 半途退出，`/etc/config/dockerd` 里的 `dockerman` 配置段没写进去，
以及 LuCI 相关缓存没清，页面可能报各种配置缺失的错。

**LuCI 模板的同类报错**：

```
Failed to load template 'dockerman/apply_widget'
Syntax error in .../apply_widget.htm:1: unfinished string near '"'
```

同一个原因 —— LuCI 编译 `.htm` 模板时会生成 Lua 代码，`\r` 落在字符串字面量里就是非法字符，
Lua 报「字符串没闭合」。

**已在 `2026.11.18-r2` 修复**：

- 源码树 33 个含 CRLF 的文本文件（脚本 / Lua / htm 模板 / css / js / json）全部转成 LF；
- `tools/build_packages.py` 打包时强制 `\r\n → \n`，并在校验阶段对 postinst/prerm/所有脚本
  断言「不含 `\r`」，一旦再出现直接打包失败；
- 新增 `tools/normalize_eol.py`（`--check` 只检查）与 `tests/test_package_eol.py`（22 项）防回归。

**已经装过坏包的用户**（r1）直接升级即可，`install.sh` 会补跑 uci-defaults：

```sh
opkg install --force-reinstall /tmp/packages/luci-app-dockerman_2026.11.18-r7_all.ipk
# 若仍提示配置段缺失，手动执行一次：
sh /etc/uci-defaults/luci-app-dockerman
rm -rf /tmp/luci-indexcache /tmp/luci-modulecache/*
/etc/init.d/rpcd reload && /etc/init.d/uhttpd restart
```

### `module 'luci.docker' not found` —— 整个 LuCI 后台都打不开

```
/usr/lib/lua/luci/ucodebridge.lua:23: /usr/lib/lua/luci/model/docker.lua:6:
  module 'luci.docker' not found:
    no file '/usr/lib/lua/luci/docker.lua'
    ...
  called from function build_pagetree (/usr/share/ucode/luci/dispatcher.uc:391)
  called from function menu_json     (/usr/share/ucode/luci/dispatcher.uc:448)
```

**含义**：`luci.docker` 是 **独立包 `luci-lib-docker`** 提供的 Docker Engine API 客户端，
原版 luci-app-dockerman 在 `luasrc/model/docker.lua` 第 6 行硬依赖它。
而 LuCI 每次构建侧边栏菜单（`menu_json` → `build_pagetree`）都要加载各应用的 model，
`require` 一失败，整棵菜单树就构建不出来 —— 所以**不是某个页面坏，是所有页面都 500**。

`luci-lib-docker` 在不少固件/新版 feed（尤其 ucode 版 LuCI 的 24.10+）里已不再收录，
之前把这条依赖去掉是错的（代码确实在用）。

**已在 `2026.11.18-r3` 修复**：

- 包内自带兜底副本 `usr/lib/lua/luci/dockerman/docker.lua`（来源 luci-lib-docker v0.3.4）；
- `model/docker.lua` 改为：系统有 `luci.docker` 就用系统的，没有就回退自带副本；
- 依赖由 `luci-lib-docker` 换成它真正需要的 `luci-lib-jsonc`，不会再因缺包而失败；
- 新增 `tests/test_docker_lib.py`（16 项），用 lupa 真实加载模块并校验 `new()` 与 API 齐全。

**`2026.11.18-r4` 顺带修掉一个权限 bug**：保存 compose 文件时用了
`fs.chmod(path, 420)`，而 OpenWrt 的 nixio 会把 mode **按八进制字符串解析**，
`420` 变成 `0420`，落盘权限成了 `r---w----`（root 能用，其它进程读不了）。
现在改为 `fs.chmod(path, "644")`，权限是正常的 `-rw-r--r--`。

> 这条经验也适用于其它 LuCI 应用：`nixio.fs.chmod` 的第二个参数要传**八进制字面量
> 字符串**（如 `"644"`）或符号串（如 `"rw-r--r--"`），传十进制 420 会得到 0420。

**急救（LuCI 已打不开时，只能用 SSH / 串口）**：
```sh
# 推荐：直接装 r7，装完后台立即恢复
opkg install --force-reinstall /tmp/upload.ipk

# 装完确认模块就位
ls -l /usr/lib/lua/luci/dockerman/docker.lua

# 清缓存重启
rm -rf /tmp/luci-indexcache /tmp/luci-modulecache/*
/etc/init.d/uhttpd restart
```

若一时拿不到新包，想先让后台能用（菜单会暂时消失）：

```sh
mv /usr/lib/lua/luci/controller/dockerman.lua /root/dockerman.lua.bak
rm -rf /tmp/luci-indexcache /tmp/luci-modulecache/*
/etc/init.d/uhttpd restart
```

之后上传安装 r7，opkg 会把 controller 文件重新写回，无需手动恢复（`/root` 下的备份可删）。

### `pkg_init_from_file: Malformed package file /tmp/upload.ipk`

说明拿到的 ipk 不是 OpenWrt 格式。**OpenWrt 的 `.ipk` 不是 Debian 的 ar 包**，
而是 `gzip( tar[ ./debian-binary, ./data.tar.gz, ./control.tar.gz ] )`：

```sh
# 正确：前 4 字节应为 1f 8b 08 00（gzip）
head -c 4 your.ipk | od -An -tx1
# 错误：若显示 21 3c 61 72（"!<arch>"），这是 Debian .deb 封装，opkg 不认
```

本目录自 `2026.11.18-r1` 起的 ipk 已改为 OpenWrt 原生封装（外层/内层 gzip 头
与官方 feed 包逐字节一致），`install.sh` 也会在安装前自检并直接报错。

### 其他常见报错

| 报错 | 处理 |
| --- | --- |
| `opkg_install_cmd: Cannot install package` | 依赖缺失：`opkg update` 后装 `luci-compat luci-lib-ip docker dockerd ttyd` |
| `check_data_file_clashes: ... wants to install ... but that file is already provided by ...` | `opkg install --force-overwrite <ipk>` |
| `pkg_hash_fetch_best_installation_candidate` / 版本比较失败 | `opkg install --force-downgrade --force-overwrite <ipk>` |
| `apk`: `UNTRUSTED signature` | 必须带 `--allow-untrusted` |
| 装完 LuCI 里看不到菜单 | 浏览器强刷 + `rm -rf /tmp/luci-indexcache* /tmp/luci-modulecache/*` 后刷新页面 |

## 七、回滚到官方 ucode 版（仅 apk 系统需要）

本包会顶掉 feed 里的 ucode/JS 版 `luci-app-dockerman`。想换回去：

```sh
# 1) 卸掉 Lua 版
apk del luci-app-dockerman

# 2) 装回 feed 版本（版本号比本包小，要允许降级）
apk add --allow-downgrade luci-app-dockerman

# 3) 若 feed 取不到，用安装前备份的文件还原（每台机器备份路径不同，见下）
ls /root/dockerman-ucode-backup/
tar -xzf /root/dockerman-ucode-backup/ucode-files.tar.gz -C /
rm -rf /tmp/luci-indexcache* /tmp/luci-modulecache/
/etc/init.d/rpcd reload && /etc/init.d/uhttpd restart
```

`/root/dockerman-ucode-backup/ucode-files.tar.gz` 里是原版全部文件
（`usr/share/ucode/luci/controller/docker.uc`、`www/luci-static/resources/view/dockerman/*`、
`menu.d/luci-app-dockerman.json`、`lib/apk/packages/luci-app-dockerman.list` 等 25 个条目）。

> 若出现过 `v2 database format error`，那份 `installed.bak` / `installed.after-install`
> 也在同一目录，别急着删。
