"""生成一个自包含的静态预览页（内嵌 CSS + JS + 模拟接口）。

    python tests/build_preview.py

产物：dist/preview-compose.html
打开后可以直接看到「Compose 编排」页面的实际外观与交互（数据为模拟数据，不连路由器）。
"""
import os
import io
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP = os.path.join(ROOT, "applications", "luci-app-dockerman")
OUT = os.path.join(ROOT, "dist", "preview-compose.html")

css = io.open(os.path.join(APP, "htdocs/luci-static/resources/dockerman/compose.css"), encoding="utf-8").read()
js = io.open(os.path.join(APP, "htdocs/luci-static/resources/dockerman/compose.js"), encoding="utf-8").read()
view = io.open(os.path.join(APP, "luasrc/view/dockerman/compose.htm"), encoding="utf-8").read()

# 去掉 LuCI 模板标签、外部样式/脚本引用
body = re.sub(r"<%.*?%>", "", view, flags=re.S)
body = re.sub(r"<link[^>]*compose\.css[^>]*>", "", body)
body = re.sub(r"<script[^>]*src=\"[^\"]*\"[^>]*>\s*</script>", "", body)
body = re.sub(r"<script[^>]*>.*?</script>", "", body, flags=re.S)

MOCK = r"""
/* ---------------- 静态预览用的模拟接口 ---------------- */
(function () {
	var PROJECTS = [
		{
			name: 'immich', key: 'immich', dir: '/root/docker-compose/immich',
			file: 'docker-compose.yml',
			files: [{ name: '.env', size: 96 }, { name: 'docker-compose.yml', size: 1284 }],
			status: {
				total: 4, running: 4, state: 'running',
				containers: [
					{ name: 'immich_server', service: 'server', state: 'running', status: 'Up 3 hours', image: 'ghcr.io/immich-app/immich-server:v1.119' },
					{ name: 'immich_ml', service: 'machine-learning', state: 'running', status: 'Up 3 hours', image: 'immich-machine-learning' },
					{ name: 'immich_redis', service: 'redis', state: 'running', status: 'Up 3 hours', image: 'redis:6.2-alpine' },
					{ name: 'immich_postgres', service: 'database', state: 'running', status: 'Up 3 hours', image: 'pgvea:14' }
				]
			},
			job: { running: false, state: 'done', rc: 0, action: 'up' }
		},
		{
			name: 'alist', key: 'alist', dir: '/root/docker-compose/alist',
			file: 'compose.yaml',
			files: [{ name: 'compose.yaml', size: 402 }],
			status: {
				total: 2, running: 1, state: 'partial',
				containers: [
					{ name: 'alist', service: 'alist', state: 'running', status: 'Up 12 minutes', image: 'xhofe/alist:latest' },
					{ name: 'alist-meta', service: 'meta', state: 'exited', status: 'Exited (0) 12 minutes ago', image: 'busybox' }
				]
			},
			job: { running: false, state: 'idle' }
		},
		{
			name: 'webstack', key: 'webstack', dir: '/root/docker-compose/webstack',
			file: 'docker-compose.yml',
			files: [{ name: 'docker-compose.yml', size: 512 }],
			status: { total: 0, running: 0, state: 'none', containers: [] },
			job: { running: false, state: 'idle' }
		},
		{
			name: 'qinglong', key: 'qinglong', dir: '/root/docker-compose/qinglong',
			file: 'docker-compose.yml',
			files: [{ name: 'docker-compose.yml', size: 640 }],
			status: {
				total: 1, running: 0, state: 'stopped',
				containers: [
					{ name: 'qinglong', service: 'qinglong', state: 'exited', status: 'Exited (143) 2 days ago', image: 'whyour/qinglong:latest' }
				]
			},
			job: { running: false, state: 'failed', rc: 1, action: 'build' }
		}
	];

	var LOG_TEXT = [
		'[静态预览] 这是日志面板，真实环境中会实时显示 docker compose 的输出。',
		'',
		'[+] Building 3.2s (8/8) FINISHED',
		' => [internal] load build definition from Dockerfile            0.1s',
		' => [1/4] FROM docker.io/library/nginx:alpine                  0.9s',
		' => [2/4] COPY ./html /usr/share/nginx/html                    0.2s',
		' => [3/4] COPY ./conf.d /etc/nginx/conf.d                      0.1s',
		' => exporting to image                                         0.4s',
		'',
		'[+] Running 3/3',
		' ✔ Network webstack_default  Created                           0.1s',
		' ✔ Container webstack-app-1  Started                           0.6s',
		' ✔ Container webstack-db-1   Started                           0.8s',
		''
	].join('\n');

	var JOB_LOG = LOG_TEXT + '\n✔ 执行完成\n';

	function json(obj) {
		return Promise.resolve({
			ok: true, status: 200,
			text: function () { return Promise.resolve(JSON.stringify(obj)); }
		});
	}

	window.fetch = function (url) {
		var cmd = (url.match(/cmd=([a-z]+)/) || [])[1];
		function qs(k) {
			var m = url.match(new RegExp('[?&]' + k + '=([^&]*)'));
			return m ? decodeURIComponent(m[1].replace(/\+/g, ' ')) : '';
		}

		if (cmd === 'list') {
			return json({
				ok: true, root: '/root/docker-compose', docker: true,
				compose: { ok: true, label: 'docker compose', version: 'Docker Compose version v2.24.0' },
				projects: PROJECTS
			});
		}
		if (cmd === 'dirs') {
			return json({
				ok: true, root: '/root/docker-compose',
				dirs: [
					{ path: '/root/docker-compose', label: '/root/docker-compose（Compose 根目录）' },
					{ path: '/root/docker-compose/immich', label: '/root/docker-compose/immich' },
					{ path: '/root/docker-compose/alist', label: '/root/docker-compose/alist' },
					{ path: '/mnt/sda1/docker', label: '/mnt/sda1/docker' }
				]
			});
		}
		if (cmd === 'browse') {
			var path = qs('path') || '/';
			var dirs;
			if (path === '/') dirs = [{ name: 'root', path: '/root' }, { name: 'mnt', path: '/mnt' }];
			else if (path === '/root') dirs = [{ name: 'docker-compose', path: '/root/docker-compose' }];
			else dirs = [{ name: 'immich', path: path + '/immich' }, { name: 'alist', path: path + '/alist' }];
			return json({ ok: true, path: path, parent: '/', writable: true, dirs: dirs });
		}
		if (cmd === 'read') {
			return json({
				ok: true,
				content: 'services:\n  app:\n    image: nginx:alpine\n    container_name: webstack\n    restart: unless-stopped\n    ports:\n      - "8080:80"\n    volumes:\n      - ./html:/usr/share/nginx/html\n',
				dir: qs('dir'), file: qs('file')
			});
		}
		if (cmd === 'logs') return json({ ok: true, text: LOG_TEXT });
		if (cmd === 'job') {
			var offset = parseInt(qs('offset') || '0', 10) || 0;
			var chunk = JOB_LOG.slice(offset, offset + 120);
			var next = offset + 120;
			var done = next >= JOB_LOG.length;
			return json({
				ok: true, text: chunk, offset: next,
				job: { running: !done, state: done ? 'done' : 'running', rc: done ? 0 : null, action: 'up', action_label: '启动' }
			});
		}
		if (cmd === 'check') return json({ ok: true, valid: true, output: '' });
		if (cmd === 'action' || cmd === 'save' || cmd === 'delete') {
			return json({ ok: true, saved: true, job: 'mock', started: true, label: '启动' });
		}
		return json({ ok: true });
	};
})();
"""

HTML = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>luci-app-dockerman · Compose 编排（静态预览）</title>
<style>
html, body {
	margin: 0; padding: 0;
	background: #f4f5f7; color: #2b2b2b;
	font-family: -apple-system, "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif;
}
.preview-note {
	background: #1f2937; color: #e5e7eb; font-size: 12.5px;
	padding: 8px 18px; line-height: 1.7;
}
.preview-note b { color: #7dd3fc; }
.preview-head {
	display: flex; align-items: center; gap: 14px; flex-wrap: wrap;
	background: #fff; border-bottom: 1px solid #e2e4e8;
	padding: 10px 18px; font-size: 13px; color: #555;
}
.preview-head .brand { font-weight: 600; color: #1f2937; font-size: 14px; }
.preview-head .tab { padding: 4px 10px; border-radius: 6px; }
.preview-head .tab.on { background: #eef2ff; color: #2563eb; font-weight: 600; }
.preview-body { max-width: 1280px; margin: 0 auto; padding: 18px 18px 40px; }
/*__CSS__*/
</style>
</head>
<body>
<div class="preview-note">
	<b>静态预览</b>：数据为模拟数据（不连接路由器）。真实页面在路由器 LuCI 的「Docker → Compose 编排」，功能与交互一致。
</div>
<div class="preview-head">
	<span class="brand">Docker</span>
	<span class="tab">概览</span>
	<span class="tab">容器</span>
	<span class="tab on">Compose 编排</span>
	<span class="tab">镜像</span>
	<span class="tab">网络</span>
	<span class="tab">存储卷</span>
	<span class="tab">设置</span>
</div>
<div class="preview-body">
__BODY__
</div>
<script>
__MOCK__
</script>
<script>
__JS__
</script>
<script>
DockermanCompose.init({
	api: '/mock/compose_api',
	edit: '#',
	list: '#',
	config: '#',
	token: 'preview'
});
</script>
</body>
</html>
"""

html = (HTML.replace("/*__CSS__*/", css)
            .replace("__BODY__", body)
            .replace("__MOCK__", MOCK)
            .replace("__JS__", js))

os.makedirs(os.path.dirname(OUT), exist_ok=True)
with io.open(OUT, "w", encoding="utf-8", newline="\n") as f:
    f.write(html)
print("已生成:", OUT, os.path.getsize(OUT), "bytes")
