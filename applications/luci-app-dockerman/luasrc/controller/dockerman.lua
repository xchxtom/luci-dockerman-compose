--[[
LuCI - Lua Configuration Interface
Copyright 2019 lisaac <https://github.com/lisaac/luci-app-dockerman>
]]--

local docker = require "luci.model.docker"
-- local uci = (require "luci.model.uci").cursor()

module("luci.controller.dockerman",package.seeall)

function index()
	entry({"admin", "docker"},
		firstchild(),
		_("Docker"),
		40).acl_depends = { "luci-app-dockerman" }

	entry({"admin", "docker", "config"},cbi("dockerman/configuration"),_("Configuration"), 8).leaf=true
	
	-- local uci = (require "luci.model.uci").cursor()
	-- if uci:get_bool("dockerd", "dockerman", "remote_endpoint") then
	-- 	local host = uci:get("dockerd", "dockerman", "remote_host")
	-- 	local port = uci:get("dockerd", "dockerman", "remote_port")
	-- 	if not host or not port then
	-- 		return
	-- 	end
	-- else
	-- 	local socket = uci:get("dockerd", "dockerman", "socket_path") or "/var/run/docker.sock"
	-- 	if socket and not nixio.fs.access(socket) then
	-- 		return
	-- 	end
	-- end

	-- if (require "luci.model.docker").new():_ping().code ~= 200 then
	-- 	return
	-- end

	entry({"admin", "docker", "overview"}, form("dockerman/overview"),_("Overview"), 2).leaf=true
	entry({"admin", "docker", "containers"}, form("dockerman/containers"), _("Containers"), 3).leaf=true
	entry({"admin", "docker", "compose"}, call("action_compose_page"), "Compose 编排", 3.5).leaf=true
	entry({"admin", "docker", "images"}, form("dockerman/images"), _("Images"), 4).leaf=true
	entry({"admin", "docker", "networks"}, form("dockerman/networks"), _("Networks"), 5).leaf=true
	entry({"admin", "docker", "volumes"}, form("dockerman/volumes"), _("Volumes"), 6).leaf=true
	entry({"admin", "docker", "events"}, call("action_events"), _("Events"), 7)

	entry({"admin", "docker", "newcontainer"}, form("dockerman/newcontainer")).leaf=true
	entry({"admin", "docker", "newnetwork"}, form("dockerman/newnetwork")).leaf=true
	entry({"admin", "docker", "container"}, form("dockerman/container")).leaf=true

	entry({"admin", "docker", "compose_edit"}, call("action_compose_edit_page")).leaf=true
	entry({"admin", "docker", "compose_api"}, call("action_compose_api")).leaf=true

	entry({"admin", "docker", "container_stats"}, call("action_get_container_stats")).leaf=true
	entry({"admin", "docker", "containers_stats"}, call("action_get_containers_stats")).leaf=true
	entry({"admin", "docker", "get_system_df"}, call("action_get_system_df")).leaf=true
	entry({"admin", "docker", "container_get_archive"}, call("download_archive")).leaf=true
	entry({"admin", "docker", "container_put_archive"}, call("upload_archive")).leaf=true
	entry({"admin", "docker", "container_list_file"}, call("list_file")).leaf=true
	entry({"admin", "docker", "container_remove_file"}, call("remove_file")).leaf=true
	entry({"admin", "docker", "container_rename_file"}, call("rename_file")).leaf=true
	entry({"admin", "docker", "container_export"}, call("export_container")).leaf=true
	entry({"admin", "docker", "images_save"}, call("save_images")).leaf=true
	entry({"admin", "docker", "images_load"}, call("load_images")).leaf=true
	entry({"admin", "docker", "images_import"}, call("import_images")).leaf=true
	entry({"admin", "docker", "images_get_tags"}, call("get_image_tags")).leaf=true
	entry({"admin", "docker", "images_tag"}, call("tag_image")).leaf=true
	entry({"admin", "docker", "images_untag"}, call("untag_image")).leaf=true
	entry({"admin", "docker", "confirm"}, call("action_confirm")).leaf=true
end

function action_get_system_df()
	local res = docker.new():df()
	luci.http.status(res.code, res.message)
	luci.http.prepare_content("application/json")
	luci.http.write_json(res.body)
end

function scandir(id, directory)
	local cmd_docker = luci.util.exec("command -v docker"):match("^.+docker") or nil
	if not cmd_docker or cmd_docker:match("^%s+$") then
		return
	end
	local i, t, popen = 0, {}, io.popen
	local uci = (require "luci.model.uci").cursor()
	local remote = uci:get_bool("dockerd", "dockerman", "remote_endpoint")
	local socket_path = not remote and uci:get("dockerd", "dockerman", "socket_path") or nil
	local host = remote and uci:get("dockerd", "dockerman", "remote_host") or nil
	local port = remote and uci:get("dockerd", "dockerman", "remote_port") or nil
	if remote and host and port then
		hosts = "tcp://" .. host .. ':'.. port
	elseif socket_path then
		hosts = "unix://" .. socket_path
	else
		return
	end
	local pfile = popen(cmd_docker .. ' -H "'.. hosts ..'" exec ' ..id .." ls -lh \""..directory.."\" | egrep -v '^total'")
	for fileinfo in pfile:lines() do
			i = i + 1
			t[i] = fileinfo
	end
	pfile:close()
	return t
end

function list_response(id, path, success)
	luci.http.prepare_content("application/json")
	local result
	if success then
			local rv = scandir(id, path)
			result = {
					ec = 0,
					data = rv
			}
	else
			result = {
					ec = 1
			}
	end
	luci.http.write_json(result)
end

function list_file(id)
	local path = luci.http.formvalue("path")
	list_response(id, path, true)
end

function rename_file(id)
	local filepath = luci.http.formvalue("filepath")
	local newpath = luci.http.formvalue("newpath")
	local cmd_docker = luci.util.exec("command -v docker"):match("^.+docker") or nil
	if not cmd_docker or cmd_docker:match("^%s+$") then
		return
	end
	local uci = (require "luci.model.uci").cursor()
	local remote = uci:get_bool("dockerd", "dockerman", "remote_endpoint")
	local socket_path = not remote and  uci:get("dockerd", "dockerman", "socket_path") or nil
	local host = remote and uci:get("dockerd", "dockerman", "remote_host") or nil
	local port = remote and uci:get("dockerd", "dockerman", "remote_port") or nil
	if remote and host and port then
		hosts = "tcp://" .. host .. ':'.. port
	elseif socket_path then
		hosts = "unix://" .. socket_path
	else
		return
	end
	local success = os.execute(cmd_docker .. ' -H "'.. hosts ..'" exec '.. id ..' mv "'..filepath..'" "'..newpath..'"')
	list_response(nixio.fs.dirname(filepath), success)
end

function remove_file(id)
	local path = luci.http.formvalue("path")
	local isdir = luci.http.formvalue("isdir")
	local cmd_docker = luci.util.exec("command -v docker"):match("^.+docker") or nil
	if not cmd_docker or cmd_docker:match("^%s+$") then
		return
	end 
	local uci = (require "luci.model.uci").cursor()
	local remote = uci:get_bool("dockerd", "dockerman", "remote_endpoint")
	local socket_path = not remote and  uci:get("dockerd", "dockerman", "socket_path") or nil
	local host = remote and uci:get("dockerd", "dockerman", "remote_host") or nil
	local port = remote and uci:get("dockerd", "dockerman", "remote_port") or nil
	if remote and host and port then
		hosts = "tcp://" .. host .. ':'.. port
	elseif socket_path then
		hosts = "unix://" .. socket_path
	else
		return
	end
	path = path:gsub("<>", "/")
	path = path:gsub(" ", "\ ")
	local success
	if isdir then
			success = os.execute(cmd_docker .. ' -H "'.. hosts ..'" exec '.. id ..' rm -r "'..path..'"')
	else
			success = os.remove(path)
	end
	list_response(nixio.fs.dirname(path), success)
end

function action_events()
	local logs = ""
	local query ={}
	local json_parse = luci.jsonc.parse

	local dk = docker.new()
	-- Get events from last 24 hours
	query["since"] = os.time() - 86400
	query["until"] = os.time()
	local events = dk:events({query = query})

	if not events then
		logs = "[ERROR] Failed to connect to Docker daemon. Please ensure Docker is running.\n"
	elseif not events.body then
		local error_msg = events.message or events.body and events.body.message or tostring(events.body) or "Unknown error"
		logs = string.format("[ERROR] Docker API error (code: %d): %s\n", events.code or 0, error_msg)
	elseif events.code ~= 200 then
		local error_msg = events.body.message or events.body or "Unknown error"
		logs = string.format("[ERROR] Docker API error (code: %d): %s\n", events.code or 0, error_msg)
	elseif type(events.body) ~= "table" and type(events.body) ~= "string" then
		logs = "[INFO] No events received in the last 24 hours.\n"
	else
		-- 统一处理：如果是字符串，转换为table；如果是table，直接使用
		local event_list = {}
		if type(events.body) == "string" and events.body ~= "" then
			-- 尝试解析JSON数组格式
			local parsed = json_parse(events.body)
			if type(parsed) == "table" then
				event_list = parsed
			else
				-- 解析失败，当作单条事件处理
				event_list = {events.body}
			end
		elseif type(events.body) == "table" then
			event_list = events.body
		end

		-- 检查事件列表是否为空
		if #event_list == 0 then
			logs = "[INFO] No events received in the last 24 hours.\n"
		else
			-- 遍历事件列表
			for _, item in ipairs(event_list) do
				local v = item
				-- 如果是字符串，尝试解析JSON
				if type(v) == "string" and v ~= "" then
					v = json_parse(v)
				end

				-- 确保v是有效的table
				if type(v) ~= "table" then
					logs = logs .. string.format("[PARSE ERROR] Invalid event data\n")
				else
					-- 解析时间戳：可读时间格式
					local ts = tonumber(v.time) or 0
					local readable_time = os.date("%Y-%m-%d %H:%M:%S", ts)

					-- 获取事件类型和动作
					local event_type = v.Type or v.type or "unknown"
					local action = v.Action or v.action or "unknown"

					-- 根据事件类型格式化输出：时间戳单独一行，其他信息分行列出
					if event_type == "container" then
						local container_id = v.Actor and v.Actor.ID or "unknown"
						-- 预计算显示值，避免在string.format参数中使用连接操作符
						local short_id = #container_id > 12 and container_id:sub(1, 12) or container_id
						local container_name = v.Actor and v.Actor.Attributes and v.Actor.Attributes.name or "unknown"
						local image = v.Actor and v.Actor.Attributes and v.Actor.Attributes.image or ""
						local display_name = container_name .. " (" .. short_id .. ")"

						logs = logs .. string.format(
							"%s\n" ..
							"%-24s %-10s %-15s\n" ..
							"%-24s %-10s %-15s\n" ..
							"%-24s %-10s %-15s\n" ..
							"%-24s %-10s %-15s\n\n",
							readable_time,
							"", "[TYPE]", event_type,
							"", "[ACTION]", action,
							"", "[CONTAINER]", display_name,
							"", "[IMAGE]", image
						)

					elseif event_type == "network" then
						local network_name = v.Actor and v.Actor.Attributes and v.Actor.Attributes.name or "unknown"
						local container_id = v.Actor and v.Actor.Attributes and v.Actor.Attributes.container or ""
						-- 预计算显示值
						local short_container = #container_id > 12 and container_id:sub(1, 12) or container_id

						logs = logs .. string.format(
							"%s\n" ..
							"%-24s %-10s %-15s\n" ..
							"%-24s %-10s %-15s\n" ..
							"%-24s %-10s %-15s\n" ..
							"%-24s %-10s %-15s\n\n",
							readable_time,
							"", "[TYPE]", event_type,
							"", "[ACTION]", action,
							"", "[NETWORK]", network_name,
							"", "[CONTAINER]", short_container
						)

					elseif event_type == "image" then
						local image_name = v.Actor and v.Actor.Attributes and v.Actor.Attributes.name or "unknown"

						logs = logs .. string.format(
							"%s\n" ..
							"%-24s %-10s %-15s\n" ..
							"%-24s %-10s %-15s\n" ..
							"%-24s %-10s %-15s\n\n",
							readable_time,
							"", "[TYPE]", event_type,
							"", "[ACTION]", action,
							"", "[IMAGE]", image_name
						)

					elseif event_type == "volume" then
						local volume_name = v.Actor and v.Actor.Attributes and v.Actor.Attributes.name or "unknown"

						logs = logs .. string.format(
							"%s\n" ..
							"%-24s %-10s %-15s\n" ..
							"%-24s %-10s %-15s\n" ..
							"%-24s %-10s %-15s\n\n",
							readable_time,
							"", "[TYPE]", event_type,
							"", "[ACTION]", action,
							"", "[VOLUME]", volume_name
						)

					else
						-- 未知类型
						local actor_id = v.Actor and v.Actor.ID or "unknown"
						local short_id = #actor_id > 12 and actor_id:sub(1, 12) or actor_id

						logs = logs .. string.format(
							"%s\n" ..
							"%-24s %-10s %-15s\n" ..
							"%-24s %-10s %-15s\n" ..
							"%-24s %-10s %-15s\n\n",
							readable_time,
							"", "[TYPE]", event_type,
							"", "[ACTION]", action,
							"", "[ID]", short_id
						)
					end
				end
			end
		end
	end

	-- 如果最终logs仍为空
	if logs == "" then
		logs = "[INFO] No events received in the last 24 hours.\n"
	end

	luci.template.render("dockerman/logs", {self={syslog = logs, title="Events"}})
end

local calculate_cpu_percent = function(d)
	if type(d) ~= "table" then
		return
	end

	local cpu_count = tonumber(d["cpu_stats"] and d["cpu_stats"]["online_cpus"])
	local cpu_percent = 0.0
	local cpu_delta = tonumber(d["cpu_stats"] and d["cpu_stats"]["cpu_usage"] and d["cpu_stats"]["cpu_usage"]["total_usage"]) - tonumber(d["precpu_stats"] and d["precpu_stats"]["cpu_usage"] and d["precpu_stats"]["cpu_usage"]["total_usage"])
	local system_delta = tonumber(d["cpu_stats"] and d["cpu_stats"]["system_cpu_usage"]) -- tonumber(d["precpu_stats"]["system_cpu_usage"])
	if system_delta and system_delta > 0.0 then
		cpu_percent = string.format("%.2f", cpu_delta / system_delta * 100.0 * cpu_count)
	end

	return cpu_percent
end

local get_memory = function(d)
	if type(d) ~= "table" then
		return
	end

	-- local limit = string.format("%.2f", tonumber(d["memory_stats"]["limit"]) / 1024 / 1024)
	-- local usage = string.format("%.2f", (tonumber(d["memory_stats"]["usage"]) - tonumber(d["memory_stats"]["stats"]["total_cache"])) / 1024 / 1024)
	-- return usage .. "MB / " .. limit.. "MB" 

	local limit = tonumber(d["memory_stats"] and d["memory_stats"]["limit"])
	local usage = tonumber(d["memory_stats"] and d["memory_stats"]["usage"]) 
	-- - tonumber(d["memory_stats"]["stats"]["total_cache"])

	return usage, limit
end

local get_rx_tx = function(d)
	if type(d) ~="table" then
		return
	end

	local data = {}
	if type(d["networks"]) == "table" then
		for e, v in pairs(d["networks"]) do
			if v then
				data[e] = {
					bw_tx = tonumber(v.tx_bytes),
					bw_rx = tonumber(v.rx_bytes)
				}
			end
		end
	end

	return data
end

local function get_stat(container_id)
	if container_id then
		local dk = docker.new()
		local response = dk.containers:inspect({id = container_id})
		if response.code == 200 and response.body and response.body.State and response.body.State.Running then
			response = dk.containers:stats({id = container_id, query = {stream = false,  ["one-shot"] = true}})
			if response.code == 200 then
				local container_stats = response.body
				local cpu_percent = calculate_cpu_percent(container_stats)
				local mem_useage, mem_limit = get_memory(container_stats)
				local bw_rxtx = get_rx_tx(container_stats)
				return response.code, response.body.message, {
					cpu_percent = cpu_percent,
					memory = {
						mem_useage = mem_useage,
						mem_limit = mem_limit
					},
					bw_rxtx = bw_rxtx
				}
			else
				return response.code, response.body.message
			end
		else
			if response.code == 200 then
				return 500, "container "..container_id.." not running"
			else
				return response.code, response.body.message
			end
		end
	else
		return 404, "No container name or id"
	end
end
function action_get_container_stats(container_id)
	local code, msg, res = get_stat(container_id)
	luci.http.status(code, msg)
	luci.http.prepare_content("application/json")
	luci.http.write_json(res)
end

function action_get_containers_stats()
	local res = luci.http.formvalue(containers) or ""
	local stats = {}
	res = luci.jsonc.parse(res.containers)
	if res and type(res) == "table" then
		for i, v in ipairs(res) do
			_,_,stats[v] = get_stat(v)
		end
	end
	luci.http.status(200, "OK")
	luci.http.prepare_content("application/json")
	luci.http.write_json(stats)
end

function action_confirm()
	local data = docker:read_status()
	if data then
		data = data:gsub("\n","<br>"):gsub(" ","&nbsp;")
		code = 202
		msg = data
	else
		code = 200
		msg = "finish"
		data = "finish"
	end

	luci.http.status(code, msg)
	luci.http.prepare_content("application/json")
	luci.http.write_json({info = data})
end

function export_container(id)
  local dk = docker.new()
  local first

  local cb = function(res, chunk)
    if res.code == 200 then
      if not first then
        first = true
        luci.http.header('Content-Disposition', 'inline; filename="'.. id ..'.tar"')
        luci.http.header('Content-Type', 'application\/x-tar')
      end
      luci.ltn12.pump.all(chunk, luci.http.write)
    else
      if not first then
        first = true
        luci.http.prepare_content("text/plain")
      end
      luci.ltn12.pump.all(chunk, luci.http.write)
    end
  end

  local res = dk.containers:export({id = id}, cb)
end

function download_archive()
	local id = luci.http.formvalue("id")
	local path = luci.http.formvalue("path")
	local filename = luci.http.formvalue("filename") or "archive"
	local dk = docker.new()
	local first

	local cb = function(res, chunk)
		if res and res.code and res.code == 200 then
			if not first then
				first = true
				luci.http.header('Content-Disposition', 'inline; filename="'.. filename .. '.tar"')
				luci.http.header('Content-Type', 'application\/x-tar')
			end
			luci.ltn12.pump.all(chunk, luci.http.write)
		else
			if not first then
				first = true
				luci.http.status(res and res.code or 500, msg or "unknow")
				luci.http.prepare_content("text/plain")
			end
			luci.ltn12.pump.all(chunk, luci.http.write)
		end
	end

	local res = dk.containers:get_archive({
		id = id,
		query = {
			path = luci.http.urlencode(path)
		}
	}, cb)
end

function upload_archive(container_id)
	local path = luci.http.formvalue("upload-path")
	local dk = docker.new()
	local ltn12 = require "luci.ltn12"

	local rec_send = function(sinkout)
		luci.http.setfilehandler(function (meta, chunk, eof)
			if chunk then
				ltn12.pump.step(ltn12.source.string(chunk), sinkout)
			end
		end)
	end

	local res = dk.containers:put_archive({
		id = container_id,
		query = {
			path = luci.http.urlencode(path)
		},
		body = rec_send
	})

	local msg = res and res.message or res.body and res.body.message or nil
	luci.http.status(res and res.code or 500, msg or "unknow")
	luci.http.prepare_content("application/json")
	luci.http.write_json({message = msg or "unknow"})
end

-- function save_images()
-- 	local names = luci.http.formvalue("names")
-- 	local dk = docker.new()
-- 	local first

-- 	local cb = function(res, chunk)
-- 		if res.code == 200 then
-- 			if not first then
-- 				first = true
-- 				luci.http.status(res.code, res.message)
-- 				luci.http.header('Content-Disposition', 'inline; filename="'.. "images" ..'.tar"')
-- 				luci.http.header('Content-Type', 'application\/x-tar')
-- 			end
-- 			luci.ltn12.pump.all(chunk, luci.http.write)
-- 		else
-- 			if not first then
-- 				first = true
-- 				luci.http.prepare_content("text/plain")
-- 			end
-- 			luci.ltn12.pump.all(chunk, luci.http.write)
-- 		end
-- 	end

-- 	docker:write_status("Images: saving" .. " " .. names .. "...")
-- 	local res = dk.images:get({
-- 		query = {
-- 			names = luci.http.urlencode(names)
-- 		}
-- 	}, cb)
-- 	docker:clear_status()

-- 	local msg = res and res.body and res.body.message or nil
-- 	luci.http.status(res.code, msg)
-- 	luci.http.prepare_content("application/json")
-- 	luci.http.write_json({message = msg})
-- end

function load_images()
	local archive = luci.http.formvalue("upload-archive")
	local dk = docker.new()
	local ltn12 = require "luci.ltn12"

	local rec_send = function(sinkout)
		luci.http.setfilehandler(function (meta, chunk, eof)
			if chunk then
				ltn12.pump.step(ltn12.source.string(chunk), sinkout)
			end
		end)
	end

	docker:write_status("Images: loading...")
	local res = dk.images:load({body = rec_send})
	local msg = res and res.body and ( res.body.message or res.body.stream or res.body.error ) or nil
	if res and res.code == 200 and msg and msg:match("Loaded image ID") then
		docker:clear_status()
	else
		docker:append_status("code:" .. (res and res.code or "500") .." ".. (msg or "unknow"))
	end

	luci.http.status(res and res.code or 500, msg or "unknow")
	luci.http.prepare_content("application/json")
	luci.http.write_json({message = msg or "unknow"})
end

function import_images()
	local src = luci.http.formvalue("src")
	local itag = luci.http.formvalue("tag")
	local dk = docker.new()
	local ltn12 = require "luci.ltn12"

	local rec_send = function(sinkout)
		luci.http.setfilehandler(function (meta, chunk, eof)
			if chunk then
				ltn12.pump.step(ltn12.source.string(chunk), sinkout)
			end
		end)
	end

	docker:write_status("Images: importing".. " ".. itag .."...\n")
	local repo = itag and itag:match("^([^:]+)")
	local tag = itag and itag:match("^[^:]-:([^:]+)")
	local res = dk.images:create({
		query = {
			fromSrc = luci.http.urlencode(src or "-"),
			repo = repo or nil,
			tag = tag or nil
		},
		body = not src and rec_send or nil
	}, docker.import_image_show_status_cb)

	local msg = res and res.body and ( res.body.message )or nil
	if not msg and #res.body == 0 then
		msg = res.body.status or res.body.error
	elseif not msg and #res.body >= 1 then
		msg = res.body[#res.body].status or res.body[#res.body].error
	end

	if res.code == 200 and msg and msg:match("sha256:") then
		docker:clear_status()
	else
		docker:append_status("code:" .. (res and res.code or "500") .." ".. (msg or "unknow"))
	end

	luci.http.status(res and res.code or 500, msg or "unknow")
	luci.http.prepare_content("application/json")
	luci.http.write_json({message = msg or "unknow"})
end

function get_image_tags(image_id)
	if not image_id then
		luci.http.status(400, "no image id")
		luci.http.prepare_content("application/json")
		luci.http.write_json({message = "no image id"})
		return
	end

	local dk = docker.new()
	local res = dk.images:inspect({
		id = image_id
	})
	local msg = res and res.body and res.body.message or nil
	luci.http.status(res and res.code or 500, msg or "unknow")
	luci.http.prepare_content("application/json")

	if res.code == 200 then
		local tags = res.body.RepoTags
		luci.http.write_json({tags = tags})
	else
		local msg = res and res.body and res.body.message or nil
		luci.http.write_json({message = msg or "unknow"})
	end
end

function tag_image(image_id)
	local src = luci.http.formvalue("tag")
	local image_id = image_id or luci.http.formvalue("id")

	if type(src) ~= "string" or not image_id then
		luci.http.status(400, "no image id or tag")
		luci.http.prepare_content("application/json")
		luci.http.write_json({message = "no image id or tag"})
		return
	end

	local repo = src:match("^([^:]+)")
	local tag = src:match("^[^:]-:([^:]+)")
	local dk = docker.new()
	local res = dk.images:tag({
		id = image_id,
		query={
			repo=repo,
			tag=tag
		}
	})
	local msg = res and res.body and res.body.message or nil
	luci.http.status(res and res.code or 500, msg or "unknow")
	luci.http.prepare_content("application/json")

	if res.code == 201 then
		local tags = res.body.RepoTags
		luci.http.write_json({tags = tags})
	else
		local msg = res and res.body and res.body.message or nil
		luci.http.write_json({message = msg or "unknow"})
	end
end

function untag_image(tag)
	local tag = tag or luci.http.formvalue("tag")

	if not tag then
		luci.http.status(400, "no tag name")
		luci.http.prepare_content("application/json")
		luci.http.write_json({message = "no tag name"})
		return
	end

	local dk = docker.new()
	local res = dk.images:inspect({name = tag})

	if res.code == 200 then
		local tags = res.body.RepoTags
		if #tags > 1 then
			local r = dk.images:remove({name = tag})
			local msg = r and r.body and r.body.message or nil
			luci.http.status(r.code, msg)
			luci.http.prepare_content("application/json")
			luci.http.write_json({message = msg})
		else
			luci.http.status(500, "Cannot remove the last tag")
			luci.http.prepare_content("application/json")
			luci.http.write_json({message = "Cannot remove the last tag"})
		end
	else
		local msg = res and res.body and res.body.message or nil
		luci.http.status(res and res.code or 500, msg or "unknow")
		luci.http.prepare_content("application/json")
		luci.http.write_json({message = msg or "unknow"})
	end
end

-------------------------------------------------------------------------------
-- Docker Compose 编排（新增）
-------------------------------------------------------------------------------

local compose = require "luci.model.dockerman.compose"

local function json_reply(tbl, code)
	luci.http.status(code or 200, (code == 200 or code == nil) and "OK" or "Error")
	luci.http.prepare_content("application/json")
	luci.http.write_json(tbl)
end

function action_compose_page()
	luci.template.render("dockerman/compose", {})
end

function action_compose_edit_page()
	luci.template.render("dockerman/compose_edit", {})
end

local compose_api = {}

compose_api["list"] = function()
	local info = compose.compose_info()
	json_reply({
		ok       = true,
		root     = compose.root(),
		docker   = compose.docker_available(),
		compose  = {
			ok      = info ~= nil,
			label   = info and info.label or "",
			version = info and info.version or "",
		},
		projects = compose.list_all(),
	})
end

compose_api["dirs"] = function()
	json_reply({ ok = true, root = compose.root(), dirs = compose.dirs() })
end

compose_api["browse"] = function()
	local data = compose.browse(luci.http.formvalue("path"))
	data.ok = true
	json_reply(data)
end

compose_api["read"] = function()
	local dir  = compose.norm_path(luci.http.formvalue("dir"))
	local file = luci.http.formvalue("file")
	if not dir then
		return json_reply({ ok = false, error = "目录参数不合法" }, 400)
	end
	local content, err = compose.read_file(dir, file)
	if not content then
		return json_reply({ ok = false, error = err }, 400)
	end
	json_reply({
		ok      = true,
		dir     = dir,
		file    = file,
		content = content,
		files   = compose.dir_files(dir),
	})
end

compose_api["save"] = function()
	local dir     = compose.norm_path(luci.http.formvalue("dir"))
	local file    = luci.http.formvalue("file") or "docker-compose.yml"
	local content = luci.http.formvalue("content")
	local start   = luci.http.formvalue("start") == "1"

	if not dir then
		return json_reply({ ok = false, error = "目录参数不合法" }, 400)
	end
	if type(content) ~= "string" then
		return json_reply({ ok = false, error = "脚本内容为空" }, 400)
	end

	local ok, err = compose.save_file(dir, file, content)
	if not ok then
		return json_reply({ ok = false, error = err }, 400)
	end

	local reply = { ok = true, saved = true, dir = dir, file = file }
	if start then
		local valid, cout = compose.check_config(dir, file)
		if not valid then
			reply.started = false
			reply.warning = "文件已保存，但 Compose 校验未通过，未自动启动：\n" .. tostring(cout)
			return json_reply(reply)
		end
		local key, jerr = compose.start_job(dir, "up", file)
		if not key then
			reply.started = false
			reply.warning = "文件已保存，但启动失败：" .. tostring(jerr)
			return json_reply(reply)
		end
		reply.started = true
		reply.job = key
	end
	json_reply(reply)
end

compose_api["upload"] = function()
	local uploads, cur = {}, nil

	luci.http.setfilehandler(function(meta, chunk, eof)
		if meta and meta.file then
			cur = { name = meta.file, chunks = {} }
			uploads[#uploads + 1] = cur
		end
		if chunk and cur then
			cur.chunks[#cur.chunks + 1] = chunk
		end
		if eof and cur then
			cur.content = table.concat(cur.chunks)
			cur.chunks = nil
			cur = nil
		end
	end)

	local base  = compose.norm_path(luci.http.formvalue("dir"))
	local name  = luci.http.formvalue("name") or ""
	local force = luci.http.formvalue("file") or ""
	local start = luci.http.formvalue("start") == "1"

	if not base then
		return json_reply({ ok = false, error = "保存位置不合法" }, 400)
	end

	local dir = base
	if name ~= "" then
		if not name:match("^[%w%-_%.]+$") then
			return json_reply({ ok = false, error = "项目名称只能包含字母、数字、. _ -" }, 400)
		end
		dir = base .. "/" .. name
	end

	if not compose.is_allowed_dir(dir) then
		return json_reply({ ok = false, error = "目标目录不在允许范围内" }, 400)
	end

	local saved, errors = {}, {}
	local mainfile
	for _, up in ipairs(uploads) do
		local fname = (#uploads == 1 and force ~= "") and force or up.name
		local ok, err = compose.save_file(dir, fname, up.content or "")
		if ok then
			saved[#saved + 1] = fname
			if not mainfile and fname:match("%.ya?ml$") then
				mainfile = fname
			end
		else
			errors[#errors + 1] = fname .. ": " .. tostring(err)
		end
	end

	if #saved == 0 then
		return json_reply({ ok = false, error = errors[1] or "没有收到文件" }, 400)
	end

	local reply = { ok = true, dir = dir, saved = saved, errors = errors }
	if start and mainfile then
		local valid, cout = compose.check_config(dir, mainfile)
		if not valid then
			reply.started = false
			reply.warning = "文件已上传，但 Compose 校验未通过，未自动启动：\n" .. tostring(cout)
			return json_reply(reply)
		end
		local key, jerr = compose.start_job(dir, "up", mainfile)
		if key then
			reply.started = true
			reply.job = key
		else
			reply.started = false
			reply.warning = "文件已上传，但启动失败：" .. tostring(jerr)
		end
	end
	json_reply(reply)
end

compose_api["action"] = function()
	local dir     = compose.norm_path(luci.http.formvalue("dir"))
	local action  = luci.http.formvalue("action") or ""
	local file    = luci.http.formvalue("file")
	local volumes = luci.http.formvalue("volumes") == "1"

	if not dir or not compose.is_allowed_dir(dir) then
		return json_reply({ ok = false, error = "目录不合法" }, 400)
	end
	if not file or file == "" then
		file = compose.find_compose_file(dir)
	end
	local key, err = compose.start_job(dir, action, file, { volumes = volumes })
	if not key then
		return json_reply({ ok = false, error = err }, 400)
	end
	json_reply({ ok = true, job = key, action = action, label = compose.ACTION_LABEL[action] })
end

compose_api["job"] = function()
	local dir = compose.norm_path(luci.http.formvalue("dir"))
	if not dir then
		return json_reply({ ok = false, error = "目录不合法" }, 400)
	end
	local offset = tonumber(luci.http.formvalue("offset")) or 0
	local text, newoffset = compose.read_job_log(dir, offset)
	json_reply({
		ok     = true,
		text   = text,
		offset = newoffset,
		job    = compose.job_state(dir),
	})
end

compose_api["logs"] = function()
	local dir  = compose.norm_path(luci.http.formvalue("dir"))
	local file = luci.http.formvalue("file")
	local tail = luci.http.formvalue("tail")
	if not dir then
		return json_reply({ ok = false, error = "目录不合法" }, 400)
	end
	if not file or file == "" then
		file = compose.find_compose_file(dir)
	end
	json_reply({ ok = true, text = compose.service_logs(dir, file, tail) })
end

compose_api["delete"] = function()
	local dir     = compose.norm_path(luci.http.formvalue("dir"))
	local rmdir   = luci.http.formvalue("rmdir") == "1"
	local volumes = luci.http.formvalue("volumes") == "1"

	if not dir or not compose.is_removable(dir) then
		return json_reply({ ok = false, error = "目录不合法或不允许删除" }, 400)
	end

	-- 任务运行中不允许删除：否则后台作业的工作目录会被当场删掉，
	-- 日志/状态与磁盘实况对不上（会留下"有容器但没项目目录"的孤儿状态）
	local cur = compose.job_state(dir)
	if cur and cur.running then
		return json_reply({ ok = false, error = "该项目有任务正在执行，请等它结束再删除" }, 409)
	end

	local file = compose.find_compose_file(dir)
	local key, err = compose.start_job(dir, "down", file, { volumes = volumes, rmdir = rmdir })
	if key then
		return json_reply({ ok = true, job = key })
	end

	-- 没有 compose 命令时，至少可以删除目录
	if rmdir then
		local ok, rerr = compose.rm_dir(dir)
		if not ok then
			return json_reply({ ok = false, error = rerr }, 400)
		end
		return json_reply({ ok = true, deleted = true })
	end

	json_reply({ ok = false, error = err }, 400)
end

compose_api["check"] = function()
	local dir  = compose.norm_path(luci.http.formvalue("dir"))
	local file = luci.http.formvalue("file")
	if not dir then
		return json_reply({ ok = false, error = "目录不合法" }, 400)
	end
	if not file or file == "" then
		file = compose.find_compose_file(dir)
	end
	if not file then
		return json_reply({ ok = false, error = "目录中没有找到 compose 文件" }, 400)
	end
	local valid, out = compose.check_config(dir, file)
	json_reply({ ok = true, valid = valid and true or false, output = out or "" })
end

function action_compose_api()
	local cmd = luci.http.formvalue("cmd") or ""
	local handler = compose_api[cmd]
	if not handler then
		return json_reply({ ok = false, error = "未知操作: " .. tostring(cmd) }, 400)
	end
	handler()
end
