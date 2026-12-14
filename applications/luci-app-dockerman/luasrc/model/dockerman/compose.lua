--[[
LuCI - Lua Configuration Interface

Docker Compose 编排支持（luci-app-dockerman 扩展）

主要职责：
  1. 扫描 Compose 项目目录，读取项目状态（容器运行情况）
  2. 保存 / 读取 / 删除 compose 脚本
  3. 在后台执行 compose 命令（build / up / down / stop ...），
     并把输出写入状态目录，前端通过轮询接口实时显示。
]]--

local fs     = require "nixio.fs"
local sys    = require "luci.sys"
local uci    = (require "luci.model.uci").cursor()

local M = {}

M.DEFAULT_ROOT    = "/root/docker-compose"
M.STATE_DIR       = "/var/run/dockerman-compose"
M.WORKER          = "/usr/libexec/dockerman/compose-job.sh"
M.REGISTRY        = "/etc/dockerman-compose.dirs"
M.MAX_FILE_SIZE   = 1048576

-- compose 默认文件查找顺序（与 docker compose 自身的优先级一致）
M.FILE_CANDIDATES = { "compose.yaml", "compose.yml", "docker-compose.yaml", "docker-compose.yml" }

-- 允许新建 / 上传 / 删除的根目录白名单
M.BASE_DIRS = { "/root", "/opt", "/srv", "/data", "/mnt", "/etc/docker", "/usr/local" }

-- 允许执行的动作（白名单，避免命令注入）
M.ACTIONS = {
	up       = { "up", "-d", "--remove-orphans" },
	upbuild  = { "up", "-d", "--build", "--remove-orphans" },
	build    = { "build" },
	pull     = { "pull" },
	start    = { "start" },
	stop     = { "stop" },
	restart  = { "restart" },
	down     = { "down", "--remove-orphans" },
}

M.ACTION_LABEL = {
	up       = "启动",
	upbuild  = "构建并启动",
	build    = "构建镜像",
	pull     = "拉取镜像",
	start    = "启动容器",
	stop     = "停止容器",
	restart  = "重启容器",
	down     = "清理（停止并移除容器）",
}

-------------------------------------------------------------------------------
-- 小工具
-------------------------------------------------------------------------------

local function trim(s)
	return (tostring(s or ""):gsub("^%s+", ""):gsub("%s+$", ""))
end
M.trim = trim

local function q(s)
	return "'" .. tostring(s or ""):gsub("'", "'\\''") .. "'"
end

local function exec(cmd)
	local f = io.popen(cmd)
	if not f then return "" end
	local out = f:read("*a") or ""
	f:close()
	return out
end

local function str_hash(s)
	local h = 5381
	for i = 1, #s do
		h = (h * 33 + s:byte(i)) % 2147483647
	end
	return h
end

function M.uci_get(key, default)
	local v = uci:get("dockerd", "dockerman", key)
	if v == nil or v == "" then return default end
	return v
end

-------------------------------------------------------------------------------
-- 路径处理
-------------------------------------------------------------------------------

function M.root()
	local r = trim(M.uci_get("compose_root", M.DEFAULT_ROOT))
	if r == "" then r = M.DEFAULT_ROOT end
	if r:sub(1, 1) ~= "/" then r = "/" .. r end
	r = r:gsub("/+$", "")
	-- 根目录不允许配置成 "/"，否则路径边界判断会失效
	if r == "" or r == "/" then r = M.DEFAULT_ROOT end
	return r
end

-- 归一化：必须是绝对路径、不允许 .. 、只允许安全字符
function M.norm_path(p)
	if type(p) ~= "string" then return nil end
	p = trim(p)
	if p == "" or p:sub(1, 1) ~= "/" then return nil end
	if p:find("%.%.") then return nil end
	if p:find("[^%w%._%-/ ]") then return nil end
	p = p:gsub("/+$", "")
	if p == "" then p = "/" end
	return p
end

function M.registry()
	local list, changed = {}, false
	local txt = fs.readfile(M.REGISTRY)
	if txt then
		for raw in txt:gmatch("[^\r\n]+") do
			local line = trim(raw)
			if line ~= "" and line:sub(1, 1) == "/" then
				line = line:gsub("/+$", "")
				if fs.stat(line, "type") == "dir" then
					list[#list + 1] = line
				else
					changed = true
				end
			end
		end
	end
	if changed then
		fs.writefile(M.REGISTRY, next(list) and (table.concat(list, "\n") .. "\n") or "")
	end
	return list
end

function M.register(dir)
	dir = (dir or ""):gsub("/+$", "")
	if dir == "" then return end
	for _, d in ipairs(M.registry()) do
		if d == dir then return end
	end
	local list = M.registry()
	list[#list + 1] = dir
	fs.writefile(M.REGISTRY, table.concat(list, "\n") .. "\n")
end

-- 所有允许操作的根目录
function M.allowed_roots()
	local roots, seen = {}, {}
	local function add(d)
		d = (d or ""):gsub("/+$", "")
		if d == "" or seen[d] then return end
		seen[d] = true
		roots[#roots + 1] = d
	end
	add(M.root())
	for _, d in ipairs(M.registry()) do add(d) end
	for _, d in ipairs(M.BASE_DIRS) do
		if fs.stat(d, "type") == "dir" then add(d) end
	end
	return roots
end

function M.is_allowed_dir(dir)
	dir = M.norm_path(dir)
	if not dir or dir == "/" then return false end
	for _, base in ipairs(M.allowed_roots()) do
		if dir == base or dir:sub(1, #base + 1) == base .. "/" then
			return true
		end
	end
	return false
end

-- 删除目录的额外保护：不能等于白名单根目录本身
function M.is_removable(dir)
	dir = M.norm_path(dir)
	if not dir or not M.is_allowed_dir(dir) then return false end
	for _, base in ipairs(M.allowed_roots()) do
		if dir == base then return false end
	end
	return true
end

function M.parent_of(path)
	path = (path or ""):gsub("/+$", "")
	if path == "" or path == "/" then return nil end
	local p = path:match("^(.*)/[^/]+$")
	if p == "" then p = "/" end
	return p
end

function M.basename(path)
	path = (path or ""):gsub("/+$", "")
	local n = path:match("([^/]+)$")
	return n or path
end

-- compose 项目名（用于 -p / 临时文件命名）
function M.project_name(dir)
	local n = M.basename(dir):lower()
	n = n:gsub("[^%w_%-%.]", "-"):gsub("%-+", "-"):gsub("^[^%w]+", "")
	if n == "" then n = "compose" end
	return n
end

function M.job_key(dir)
	return M.project_name(dir) .. "-" .. string.format("%x", str_hash(dir))
end

-------------------------------------------------------------------------------
-- compose 命令探测
-------------------------------------------------------------------------------

function M.docker_host()
	if uci:get_bool("dockerd", "dockerman", "remote_endpoint") then
		local h = uci:get("dockerd", "dockerman", "remote_host")
		local p = uci:get("dockerd", "dockerman", "remote_port") or "2375"
		if h and h ~= "" then
			return "tcp://" .. h .. ":" .. p
		end
		return nil
	end
	local sock = uci:get("dockerd", "dockerman", "socket_path")
	if sock and sock ~= "" and sock ~= "/var/run/docker.sock" then
		return "unix://" .. sock
	end
	return nil
end

function M.docker_available()
	return sys.call("command -v docker >/dev/null 2>&1") == 0
end

function M.compose_info()
	if M._info ~= nil then return M._info or nil end

	local forced = M.uci_get("compose_cmd", "auto")
	local function probe(cmd, bin, pre, label)
		if sys.call(cmd .. " >/dev/null 2>&1") == 0 then
			local ver = trim(exec(cmd .. " 2>&1 | head -n 1"))
			return { bin = bin, pre = pre, label = label, version = ver }
		end
	end

	local info
	if forced == "docker" then
		info = probe("docker compose version", "docker", { "compose" }, "docker compose")
	elseif forced == "docker-compose" then
		info = probe("docker-compose version", "docker-compose", {}, "docker-compose")
	else
		info = probe("docker compose version", "docker", { "compose" }, "docker compose")
			or probe("docker-compose version", "docker-compose", {}, "docker-compose")
	end

	M._info = info or false
	return M._info or nil
end

-- 是否是 compose 默认文件名（默认文件名不需要 -f 参数，可自动叠加 override 文件）
function M.is_default_file(file)
	for _, n in ipairs(M.FILE_CANDIDATES) do
		if file == n then return true end
	end
	return false
end

-------------------------------------------------------------------------------
-- 目录 / 项目信息
-------------------------------------------------------------------------------

function M.find_compose_file(dir)
	for _, n in ipairs(M.FILE_CANDIDATES) do
		if fs.access(dir .. "/" .. n) then return n end
	end
	local found = {}
	local ok, iter = pcall(fs.dir, dir)
	if ok then
		for name in iter do
			if name:match("%.ya?ml$") then found[#found + 1] = name end
		end
	end
	table.sort(found)
	return found[1]
end

function M.dir_files(dir)
	local list = {}
	local ok, iter = pcall(fs.dir, dir)
	if not ok then return list end
	local names = {}
	for name in iter do
		if name:match("%.ya?ml$") or name:match("^%.env") then
			names[#names + 1] = name
		end
	end
	table.sort(names)
	for _, name in ipairs(names) do
		local p = dir .. "/" .. name
		local t = fs.stat(p, "type")
		if t == "reg" or t == "lnk" then
			list[#list + 1] = {
				name  = name,
				size  = tonumber(fs.stat(p, "size") or 0),
				mtime = tonumber(fs.stat(p, "mtime") or 0),
			}
		end
	end
	return list
end

-- 一次性拿到所有 compose 容器的状态，按工作目录分组
function M.status_map()
	local map = {}
	local host = M.docker_host()
	local fmt = "{{.Names}}|{{.State}}|{{.Status}}|{{.Image}}|{{.Label \"com.docker.compose.service\"}}|{{.Label \"com.docker.compose.project.working_dir\"}}|{{.Label \"com.docker.compose.project\"}}"
	local cmd = (host and ("DOCKER_HOST=" .. q(host) .. " ") or "")
		.. "docker ps -a --filter \"label=com.docker.compose.project\" --format '" .. fmt .. "' 2>/dev/null"

	for line in exec(cmd):gmatch("[^\r\n]+") do
		local f = {}
		for part in (line .. "|"):gmatch("([^|]*)|") do
			f[#f + 1] = part
		end
		if #f >= 7 then
			local wd = trim(f[6]):gsub("/+$", "")
			if wd ~= "" then
				map[wd] = map[wd] or {}
				map[wd][#map[wd] + 1] = {
					name    = f[1],
					state   = f[2],
					status  = f[3],
					image   = f[4],
					service = f[5],
					project = f[7],
				}
			end
		end
	end
	return map
end

function M.build_status(containers)
	local running = 0
	for _, c in ipairs(containers or {}) do
		if c.state == "running" then running = running + 1 end
	end
	local total = #(containers or {})
	local state
	if total == 0 then
		state = "none"
	elseif running == total then
		state = "running"
	elseif running == 0 then
		state = "stopped"
	else
		state = "partial"
	end
	return { total = total, running = running, state = state, containers = containers or {} }
end

function M.job_paths(dir)
	local key = M.job_key(dir)
	return M.STATE_DIR .. "/" .. key .. ".log", M.STATE_DIR .. "/" .. key .. ".status"
end

function M.job_state(dir)
	local _, sp = M.job_paths(dir)
	local st = fs.readfile(sp)
	if not st then return { running = false, state = "idle" } end

	local lines = {}
	for l in st:gmatch("[^\r\n]+") do lines[#lines + 1] = l end

	local state = lines[1] or "idle"
	local job = { state = state, action = lines[3], time = lines[4], action_label = M.ACTION_LABEL[lines[3] or ""] }
	if state == "running" then
		local pid = tonumber(lines[2])
		if pid and fs.access("/proc/" .. pid) then
			job.running = true
		else
			job.running = false
			job.state = "finished"
		end
	else
		job.running = false
		job.rc = tonumber(lines[2]) or 0
		if state == "done" then job.state = "done" end
	end
	return job
end

-- 扫描全部 compose 项目
function M.list_all()
	local root   = M.root()
	local status = M.status_map()
	local projects, seen = {}, {}

	local function add_project(dir, registered)
		dir = (dir or ""):gsub("/+$", "")
		if dir == "" or seen[dir] then return end
		if fs.stat(dir, "type") ~= "dir" then return end
		local file = M.find_compose_file(dir)
		if not file then return end
		seen[dir] = true

		local p = {
			name       = M.basename(dir),
			key        = M.project_name(dir),
			dir        = dir,
			file       = file,
			registered = registered and true or false,
			files      = M.dir_files(dir),
			status     = M.build_status(status[dir]),
		}
		p.job = M.job_state(dir)
		projects[#projects + 1] = p
	end

	if fs.stat(root, "type") == "dir" then
		add_project(root)
		local ok, iter = pcall(fs.dir, root)
		if ok then
			local subs = {}
			for name in iter do
				if name:sub(1, 1) ~= "." and fs.stat(root .. "/" .. name, "type") == "dir" then
					subs[#subs + 1] = name
				end
			end
			table.sort(subs)
			for _, name in ipairs(subs) do
				add_project(root .. "/" .. name)
			end
		end
	end

	for _, dir in ipairs(M.registry()) do
		add_project(dir, true)
	end

	table.sort(projects, function(a, b) return a.dir < b.dir end)
	return projects
end

-------------------------------------------------------------------------------
-- 文件读写
-------------------------------------------------------------------------------

function M.check_filename(file)
	if type(file) ~= "string" or file == "" then return false end
	if not file:match("^[%w%-_%.]+$") then return false end
	if file:match("^%.") and file ~= ".env" then return false end
	return file:match("%.ya?ml$") ~= nil or file == ".env"
end

function M.save_file(dir, file, content)
	if not M.is_allowed_dir(dir) then return nil, "目录不在允许范围内" end
	if not M.check_filename(file) then return nil, "文件名不合法（只允许字母数字 . _ -，且需为 .yml/.yaml/.env）" end
	if type(content) ~= "string" then return nil, "内容为空" end
	if #content > M.MAX_FILE_SIZE then return nil, "文件超过 1MB 限制" end
	if content:find("\0", 1, true) then return nil, "文件包含二进制内容" end

	if fs.stat(dir, "type") ~= "dir" then
		local ok, err = fs.mkdirr(dir)
		if not ok then return nil, "创建目录失败: " .. tostring(err) end
	end

	local path = dir .. "/" .. file
	local ok, err = fs.writefile(path, content)
	if not ok then return nil, "写入失败: " .. tostring(err) end
	-- 注意：nixio 的 chmod 会把 mode 转成字符串再按八进制解析，
	-- 写数字 420 会得到 0420（r---w----），必须写成 "644" 这种八进制字面量形式。
	fs.chmod(path, "644")

	-- 保存在 Compose 根目录之外的项目，登记到注册表，保证列表页可以扫描到
	local root = M.root()
	if dir ~= root and dir:sub(1, #root + 1) ~= root .. "/" then
		M.register(dir)
	end

	return true
end

function M.read_file(dir, file)
	if not M.is_allowed_dir(dir) then return nil, "目录不在允许范围内" end
	if not M.check_filename(file) then return nil, "文件名不合法" end
	local content = fs.readfile(dir .. "/" .. file)
	if content == nil then return nil, "读取失败，文件可能不存在" end
	return content
end

function M.rm_dir(dir)
	if not M.is_removable(dir) then return nil, "目录不允许删除" end
	local ok = sys.call("rm -rf " .. q(dir))
	if ok ~= 0 then return nil, "删除失败" end
	return true
end

-------------------------------------------------------------------------------
-- 目录选择
-------------------------------------------------------------------------------

function M.dirs()
	local out, seen = {}, {}
	local function add(p, label)
		p = (p or ""):gsub("/+$", "")
		if p == "" or seen[p] then return end
		if fs.stat(p, "type") ~= "dir" then return end
		seen[p] = true
		out[#out + 1] = { path = p, label = label or p }
	end

	local root = M.root()
	if fs.stat(root, "type") == "dir" then
		add(root, root .. "（Compose 根目录）")
		local subs = {}
		local ok, iter = pcall(fs.dir, root)
		if ok then
			for name in iter do
				if name:sub(1, 1) ~= "." and fs.stat(root .. "/" .. name, "type") == "dir" then
					subs[#subs + 1] = name
				end
			end
			table.sort(subs)
			for _, name in ipairs(subs) do
				add(root .. "/" .. name, root .. "/" .. name)
			end
		end
	else
		-- 根目录尚未创建：仍然作为首选，保存时会自动创建
		if not seen[root] then
			seen[root] = true
			out[#out + 1] = { path = root, label = root .. "（Compose 根目录，将自动创建）" }
		end
		add(M.parent_of(root))
	end

	for _, d in ipairs(M.registry()) do
		add(d, d .. "（已注册）")
	end

	for _, d in ipairs(M.BASE_DIRS) do
		add(d)
	end

	local ok, iter = pcall(fs.dir, "/mnt")
	if ok then
		local names = {}
		for name in iter do
			if name:sub(1, 1) ~= "." and fs.stat("/mnt/" .. name, "type") == "dir" then
				names[#names + 1] = name
			end
		end
		table.sort(names)
		for _, name in ipairs(names) do add("/mnt/" .. name) end
	end

	return out
end

function M.browse(path)
	path = M.norm_path(path) or "/"
	local dirs = {}
	local ok, iter = pcall(fs.dir, path)
	if ok then
		local names = {}
		for name in iter do
			if name:sub(1, 1) ~= "." and name ~= "proc" and name ~= "sys" and name ~= "dev" then
				local full = (path == "/" and "" or path) .. "/" .. name
				if fs.stat(full, "type") == "dir" then names[#names + 1] = name end
			end
		end
		table.sort(names)
		for _, name in ipairs(names) do
			dirs[#dirs + 1] = { name = name, path = (path == "/" and "" or path) .. "/" .. name }
		end
	end

	return {
		path     = path,
		parent   = M.parent_of(path) or path,
		dirs     = dirs,
		writable = M.is_allowed_dir(path),
	}
end

-------------------------------------------------------------------------------
-- 执行 compose
-------------------------------------------------------------------------------

local function base_argv(dir, file, extra)
	local info = M.compose_info()
	if not info then return nil, "未检测到 docker compose 命令" end

	local argv = { info.bin }
	for _, a in ipairs(info.pre) do argv[#argv + 1] = a end
	if file and not M.is_default_file(file) then
		argv[#argv + 1] = "-f"
		argv[#argv + 1] = dir .. "/" .. file
	end
	for _, a in ipairs(extra or {}) do argv[#argv + 1] = a end
	return argv
end

function M.action_args(action, opts)
	local t = M.ACTIONS[action]
	if not t then return nil end
	local args = {}
	for _, a in ipairs(t) do args[#args + 1] = a end
	if action == "down" and opts and opts.volumes then
		args[#args + 1] = "-v"
	end
	return args
end

-- 同步执行（用于 config 校验、日志读取）
function M.exec_sync(dir, file, args)
	local argv, err = base_argv(dir, file, args)
	if not argv then return nil, err end
	local host = M.docker_host()
	local cmd = "cd " .. q(dir) .. " && "
	if host then cmd = cmd .. "DOCKER_HOST=" .. q(host) .. " " end
	local parts = {}
	for _, a in ipairs(argv) do parts[#parts + 1] = q(a) end
	cmd = cmd .. table.concat(parts, " ") .. " 2>&1; echo \"__RC__$?\""

	local out = exec(cmd)
	local rc = 0
	out = out:gsub("__RC__(%d+)\r?\n?$", function(c) rc = tonumber(c); return "" end)
	return out, rc
end

function M.check_config(dir, file)
	local out, rc = M.exec_sync(dir, file, { "config", "--quiet" })
	if rc == 0 then return true, out end
	if out == nil then return false, "未检测到 docker compose 命令" end
	return false, out ~= "" and out or ("compose 校验失败，退出码 " .. tostring(rc))
end

function M.service_logs(dir, file, tail)
	tail = tonumber(tail) or 200
	if tail < 10 then tail = 10 end
	if tail > 2000 then tail = 2000 end
	local out, rc = M.exec_sync(dir, file, { "logs", "--tail", tostring(tail), "--no-color", "--timestamps" })
	if out == nil then return "未检测到 docker compose 命令\n" end
	if out == "" then
		return "（暂无日志输出）\n"
	end
	return out
end

-- 后台执行；返回 job key
function M.start_job(dir, action, file, opts)
	opts = opts or {}
	local info = M.compose_info()
	if not info then return nil, "未检测到 docker compose 命令，请先安装 docker-compose" end
	if fs.stat(dir, "type") ~= "dir" then return nil, "项目目录不存在" end

	local args = M.action_args(action, opts)
	if not args then return nil, "不支持的操作: " .. tostring(action) end

	local argv = base_argv(dir, file, args)
	if not argv then return nil, "未检测到 docker compose 命令" end

	fs.mkdirr(M.STATE_DIR)
	local key = M.job_key(dir)

	local parts = {
		"sh", q(M.WORKER), q(key), q(dir), q(M.docker_host() or ""),
		q(action), q(opts.rmdir and "1" or "0"), "--",
	}
	for _, a in ipairs(argv) do parts[#parts + 1] = q(a) end

	local cmd = table.concat(parts, " ") .. " >/dev/null 2>&1 </dev/null &"
	sys.call(cmd)

	return key
end

-- 增量读取任务日志
function M.read_job_log(dir, offset)
	local lp, _ = M.job_paths(dir)
	offset = tonumber(offset) or 0

	local f = io.open(lp, "rb")
	if not f then
		return "", 0, offset > 0
	end
	local size = f:seek("end") or 0
	if offset > size then offset = 0 end
	f:seek("set", offset)
	local data = f:read(size - offset) or ""
	f:close()

	if #data > 65536 then
		data = data:sub(-65536)
		offset = size - #data
	else
		offset = size
	end
	return data, offset
end

return M
