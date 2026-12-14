/* ---------------------------------------------------------------------------
 * luci-app-dockerman / Docker Compose 编排前端逻辑
 * ------------------------------------------------------------------------- */
(function () {
	'use strict';

	var cfg = { api: '', edit: '', list: '', config: '', token: '' };

	var S = {
		projects: [],
		dirs: [],
		root: '',
		composeOk: true,
		composeLabel: '',
		dockerOk: true,
		drawer: { dir: '', file: '', tab: 'service' },
		jobOffset: 0,
		jobTimer: null,
		logTimer: null,
		browse: { path: '/', target: null },
		del: { dir: '', file: '', mode: 'delete' },
		edit: { dir: '', file: '' },
		busy: false
	};

	var TEMPLATES = {
		blank: '',
		nginx: [
			'services:',
			'  nginx:',
			'    image: nginx:alpine',
			'    container_name: nginx',
			'    restart: unless-stopped',
			'    ports:',
			'      - "8080:80"',
			'    volumes:',
			'      - ./html:/usr/share/nginx/html',
			'      - ./conf.d:/etc/nginx/conf.d',
			'    environment:',
			'      TZ: Asia/Shanghai'
		].join('\n'),
		mysql: [
			'services:',
			'  mysql:',
			'    image: mysql:8.0',
			'    container_name: mysql',
			'    restart: unless-stopped',
			'    ports:',
			'      - "3306:3306"',
			'    environment:',
			'      MYSQL_ROOT_PASSWORD: change_me',
			'      TZ: Asia/Shanghai',
			'    volumes:',
			'      - ./data:/var/lib/mysql'
		].join('\n'),
		redis: [
			'services:',
			'  redis:',
			'    image: redis:alpine',
			'    container_name: redis',
			'    restart: unless-stopped',
			'    ports:',
			'      - "6379:6379"',
			'    command: redis-server --appendonly yes',
			'    volumes:',
			'      - ./data:/data'
		].join('\n'),
		postgres: [
			'services:',
			'  postgres:',
			'    image: postgres:16-alpine',
			'    container_name: postgres',
			'    restart: unless-stopped',
			'    ports:',
			'      - "5432:5432"',
			'    environment:',
			'      POSTGRES_PASSWORD: change_me',
			'      TZ: Asia/Shanghai',
			'    volumes:',
			'      - ./data:/var/lib/postgresql/data'
		].join('\n'),
		alist: [
			'services:',
			'  alist:',
			'    image: xhofe/alist:latest',
			'    container_name: alist',
			'    restart: unless-stopped',
			'    ports:',
			'      - "5244:5244"',
			'    volumes:',
			'      - ./data:/opt/alist/data',
			'    environment:',
			'      PUID: 0',
			'      PGID: 0',
			'      UMASK: 022'
		].join('\n'),
		webstack: [
			'services:',
			'  app:',
			'    image: nginx:alpine',
			'    container_name: webstack',
			'    restart: unless-stopped',
			'    ports:',
			'      - "8090:80"',
			'    volumes:',
			'      - ./www:/usr/share/nginx/html:ro'
		].join('\n')
	};

	/* ------------------------------------------------------------- 基础工具 */

	function $(sel, root) { return (root || document).querySelector(sel); }
	function $all(sel, root) { return Array.prototype.slice.call((root || document).querySelectorAll(sel)); }

	function esc(s) {
		return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
			return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
		});
	}

	/* Lua 端空数组会被序列化成 {}，这里统一转成数组 */
	function arr(v) {
		if (Array.isArray(v)) return v;
		if (!v || typeof v !== 'object') return [];
		var out = [];
		Object.keys(v).forEach(function (k) { out.push(v[k]); });
		return out;
	}

	function num(v) { var n = Number(v); return isFinite(n) ? n : 0; }

	function token() {
		return cfg.token || (window.L && L.env && L.env.token) || '';
	}

	function on(el, ev, fn) {
		if (el) el.addEventListener(ev, fn);
	}

	function fmtSize(n) {
		n = Number(n) || 0;
		if (n > 1048576) return (n / 1048576).toFixed(1) + ' MB';
		if (n > 1024) return (n / 1024).toFixed(1) + ' KB';
		return n + ' B';
	}

	function toast(msg, type) {
		var el = document.createElement('div');
		el.className = 'dc-toast' + (type ? ' ' + type : '');
		el.textContent = msg;
		document.body.appendChild(el);
		window.setTimeout(function () {
			if (el.parentNode) el.parentNode.removeChild(el);
		}, type === 'err' ? 9000 : 3500);
	}

	/* 依据主题背景推算弹窗 / 抽屉的底色，兼容明暗主题 */
	function applyTheme() {
		var page = $('.dc-page');
		if (!page) return;
		try {
			var bg = getComputedStyle(document.body).backgroundColor || '';
			var m = bg.match(/(\d+)\s*,\s*(\d+)\s*,\s*(\d+)/);
			var dark = false;
			if (m) {
				var lum = (0.299 * +m[1] + 0.587 * +m[2] + 0.114 * +m[3]);
				dark = lum < 128;
			} else if (window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches) {
				dark = true;
			}
			page.style.setProperty('--dc-surface', dark ? '#1d1f21' : '#ffffff');
			page.style.setProperty('--dc-fg', dark ? '#e6e6e6' : '#222222');
		} catch (e) { /* ignore */ }
	}

	/* ------------------------------------------------------------- 请求封装 */

	function req(method, cmd, params) {
		var url = cfg.api + '?cmd=' + encodeURIComponent(cmd);
		var opts = { method: method, credentials: 'same-origin', headers: {} };

		if (method === 'POST') {
			var body = new URLSearchParams();
			Object.keys(params || {}).forEach(function (k) {
				if (params[k] !== undefined && params[k] !== null) body.append(k, params[k]);
			});
			if (token()) body.append('token', token());
			opts.body = body;
			opts.headers['Content-Type'] = 'application/x-www-form-urlencoded; charset=UTF-8';
		} else if (params) {
			var qs = new URLSearchParams();
			Object.keys(params).forEach(function (k) {
				if (params[k] !== undefined && params[k] !== null) qs.append(k, params[k]);
			});
			var str = qs.toString();
			if (str) url += '&' + str;
		}

		return fetch(url, opts).then(function (res) {
			return res.text().then(function (text) {
				var json = null;
				try { json = JSON.parse(text); } catch (e) { json = null; }
				if (!json) {
					throw new Error('服务器返回异常（' + res.status + '）：' + text.slice(0, 200));
				}
				if (json.ok === false) throw new Error(json.error || '操作失败');
				return json;
			});
		});
	}

	/* ------------------------------------------------------------- 列表渲染 */

	function stateMeta(st) {
		var map = {
			running: { cls: 'ok', text: '运行中' },
			partial: { cls: 'warn', text: '部分运行' },
			stopped: { cls: 'off', text: '已停止' },
			none: { cls: 'none', text: '未创建' }
		};
		return map[st.state] || map.none;
	}

	function cardHtml(p) {
		var st = p.status || { total: 0, running: 0, state: 'none' };
		var containers = arr(st.containers);
		var files = arr(p.files);
		st.total = num(st.total);
		st.running = num(st.running);
		if (!st.state) st.state = containers.length ? 'stopped' : 'none';
		var meta = stateMeta(st);
		var dir = esc(p.dir);
		var file = esc(p.file || '');

		var chips = containers.map(function (c) {
			var cc = c.state === 'running' ? 'ok' : (c.state === 'paused' || c.state === 'restarting' ? 'warn' : 'off');
			var nm = c.service || c.name || '';
			var tip = (c.name || '') + ' · ' + (c.status || '') + (c.image ? ' · ' + c.image : '');
			return '<span class="dc-chip ' + cc + '" title="' + esc(tip) + '">' + esc(nm) + '</span>';
		}).join('');
		if (!chips) chips = '<span class="dc-chip off">暂无容器</span>';

		var jobline = '';
		if (p.job && p.job.running) {
			jobline = '<div class="dc-jobline"><span class="dc-spin"></span>' +
				esc(p.job.action_label || p.job.action || '处理') + '中…' +
				'<button class="dc-btn" data-act="viewjob" data-dir="' + dir + '">查看输出</button></div>';
		}

		var startStop = (st.state === 'running')
			? '<button class="dc-btn" data-act="stop" data-dir="' + dir + '" data-file="' + file + '">停止</button>'
			: '<button class="dc-btn primary" data-act="up" data-dir="' + dir + '" data-file="' + file + '">启动</button>';

		var restart = '<button class="dc-btn" data-act="restart" data-dir="' + dir + '" data-file="' + file + '"' +
			(st.total ? '' : ' disabled') + '>重启</button>';

		var extra = files.length > 1 ? ' <span class="dc-hint">(共 ' + files.length + ' 个文件)</span>' : '';

		return '' +
			'<div class="dc-card" data-dir="' + dir + '">' +
				'<div class="dc-card-head">' +
					'<div class="dc-card-name"><span class="dc-dot ' + meta.cls + '"></span>' + esc(p.name) + '</div>' +
					'<span class="dc-badge ' + meta.cls + '">' + meta.text + ' ' + (st.running || 0) + '/' + (st.total || 0) + '</span>' +
				'</div>' +
				'<div class="dc-path">' + dir + '<br>' + file + extra + '</div>' +
				'<div class="dc-chips">' + chips + '</div>' +
				jobline +
				'<div class="dc-card-foot">' +
					startStop + restart +
					'<button class="dc-btn" data-act="build" data-dir="' + dir + '" data-file="' + file + '">构建</button>' +
					'<button class="dc-btn" data-act="clear" data-dir="' + dir + '" data-file="' + file + '">清理</button>' +
					'<button class="dc-btn" data-act="logs" data-dir="' + dir + '" data-file="' + file + '">日志</button>' +
					'<button class="dc-btn" data-act="edit" data-dir="' + dir + '" data-file="' + file + '">编辑</button>' +
					'<button class="dc-btn danger" data-act="delete" data-dir="' + dir + '" data-file="' + file + '">删除</button>' +
				'</div>' +
			'</div>';
	}

	function emptyHtml() {
		return '<div class="dc-empty">' +
			'<strong>还没有 Compose 项目</strong><br>' +
			'点击右上角「新建编排」输入脚本，或「上传脚本」导入已有的 compose 文件。<br>' +
			'Suggested root: <code>' + esc(S.root || '/root/docker-compose') + '</code>' +
			'</div>';
	}

	function render() {
		var grid = $('#dc-grid');
		if (!grid) return;
		grid.innerHTML = S.projects.length ? S.projects.map(cardHtml).join('') : emptyHtml();
		$('#dc-root').textContent = S.root || '';
		$('#dc-count').textContent = S.projects.length;

		var alert = $('#dc-alert');
		if (!S.composeOk) {
			alert.hidden = false;
			alert.className = 'dc-alert';
			alert.innerHTML = '未检测到 <code>docker compose</code> 命令，无法执行构建 / 启动等操作。<br>' +
				'请先在路由器上安装：<code>opkg update &amp;&amp; opkg install docker-compose</code>' +
				'（或在「设置」中指定其他调用方式）。';
		} else if (!S.dockerOk) {
			alert.hidden = false;
			alert.className = 'dc-alert';
			alert.textContent = '未检测到 docker 命令，请确认 Docker 已安装并运行。';
		} else {
			alert.hidden = true;
		}
	}

	function refresh(silent) {
		if (S.busy) return Promise.resolve();
		S.busy = true;
		var btn = $('#dc-refresh');
		if (btn && !silent) btn.disabled = true;

		return req('GET', 'list').then(function (j) {
			S.projects = arr(j.projects);
			S.root = j.root || '';
			S.composeOk = !!(j.compose && j.compose.ok);
			S.composeLabel = (j.compose && j.compose.label) || '';
			S.dockerOk = !!j.docker;
			render();
		}).catch(function (e) {
			toast(e.message, 'err');
		}).then(function () {
			S.busy = false;
			if (btn) btn.disabled = false;
		});
	}

	/* ------------------------------------------------------------- 执行动作 */

	function runAction(dir, action, file, extra) {
		var params = { dir: dir, action: action };
		if (file) params.file = file;
		if (extra && extra.volumes) params.volumes = '1';

		return req('POST', 'action', params).then(function (j) {
			toast('已开始执行：' + (j.label || action));
			openDrawer(dir, file || '', 'job');
		}).catch(function (e) {
			toast(e.message, 'err');
		});
	}

	function stopJobPoll() {
		if (S.jobTimer) { clearInterval(S.jobTimer); S.jobTimer = null; }
	}

	function pollJob(dir, reset) {
		stopJobPoll();
		if (reset) {
			S.jobOffset = 0;
			$('#dc-log').textContent = '';
		}
		var grace = 15;  /* 任务刚启动时状态文件可能还没写入 */
		var tick = function () {
			req('GET', 'job', { dir: dir, offset: S.jobOffset }).then(function (j) {
				if (S.drawer.dir !== dir) return;
				if (j.text) appendLog(j.text);
				S.jobOffset = j.offset || S.jobOffset;
				setJobTitle(j.job);

				if (j.job && j.job.state === 'idle') {
					if (--grace <= 0) {
						stopJobPoll();
						toast('未能读取任务状态，请稍后刷新查看结果', 'warn');
					}
					return;
				}

				if (!j.job || !j.job.running) {
					stopJobPoll();
					if (j.job && j.job.state === 'failed') {
						toast('执行失败，请查看输出日志', 'err');
					} else if (j.job && j.job.state === 'done') {
						toast('执行完成');
					}
					window.setTimeout(function () { refresh(true); }, 500);
				}
			}).catch(function (e) {
				stopJobPoll();
				toast(e.message, 'err');
			});
		};
		tick();
		S.jobTimer = setInterval(tick, 1200);
	}

	/* ------------------------------------------------------------- 抽屉 */

	function appendLog(text) {
		var pre = $('#dc-log');
		if (!pre || !text) return;
		var bottom = pre.scrollTop + pre.clientHeight >= pre.scrollHeight - 60;
		pre.textContent += text;
		if (bottom) pre.scrollTop = pre.scrollHeight;
	}

	function setJobTitle(job) {
		var el = $('#dc-job-state');
		if (!el) return;
		if (!job) { el.textContent = ''; return; }
		if (job.running) {
			el.textContent = '● ' + (job.action_label || job.action || '执行') + '中…';
		} else if (job.state === 'failed') {
			el.textContent = '✖ 执行失败（退出码 ' + (job.rc == null ? '?' : job.rc) + '）';
		} else if (job.state === 'done') {
			el.textContent = '✔ 执行完成';
		} else {
			el.textContent = '';
		}
	}

	function setTab(tab) {
		S.drawer.tab = tab;
		$all('#dc-tabs button').forEach(function (b) {
			b.classList.toggle('on', b.dataset.tab === tab);
		});
		$('#dc-log').textContent = '';
		if (S.logTimer) { clearInterval(S.logTimer); S.logTimer = null; }

		if (tab === 'service') {
			stopJobPoll();
			loadServiceLogs();
			S.logTimer = setInterval(function () {
				if ($('#dc-log-auto') && $('#dc-log-auto').checked) loadServiceLogs();
			}, 4000);
		} else {
			pollJob(S.drawer.dir, true);
		}
	}

	function loadServiceLogs() {
		if (!S.drawer.dir) return Promise.resolve();
		return req('GET', 'logs', { dir: S.drawer.dir, file: S.drawer.file, tail: 300 }).then(function (j) {
			var pre = $('#dc-log');
			var bottom = pre.scrollTop + pre.clientHeight >= pre.scrollHeight - 60;
			pre.textContent = j.text || '（暂无日志）\n';
			if (bottom) pre.scrollTop = pre.scrollHeight;
		}).catch(function (e) {
			$('#dc-log').textContent = '读取日志失败：' + e.message;
		});
	}

	function openDrawer(dir, file, tab) {
		S.drawer.dir = dir;
		S.drawer.file = file || '';
		$('#dc-drawer').hidden = false;
		$('#dc-drawer-title').textContent = dir + (file ? ' / ' + file : '');
		setJobTitle(null);
		setTab(tab || 'service');
	}

	function closeDrawer() {
		if (S.jobTimer) { clearInterval(S.jobTimer); S.jobTimer = null; }
		if (S.logTimer) { clearInterval(S.logTimer); S.logTimer = null; }
		$('#dc-drawer').hidden = true;
		S.drawer.dir = '';
	}

	/* ------------------------------------------------------------- 弹窗通用 */

	function openModal(id) { var m = $('#' + id); if (m) m.hidden = false; }
	function closeModal(id) { var m = $('#' + id); if (m) m.hidden = true; }

	function closeAllModals() {
		$all('.dc-modal').forEach(function (m) { m.hidden = true; });
	}

	/* ------------------------------------------------------------- 目录选择 */

	function loadDirs(force) {
		if (S.dirs.length && !force) return Promise.resolve(S.dirs);
		return req('GET', 'dirs').then(function (j) {
			S.dirs = arr(j.dirs);
			if (j.root) S.root = j.root;
			return S.dirs;
		});
	}

	function fillDirSelect(sel, dirs, selected) {
		if (!sel) return;
		var html = dirs.map(function (d) {
			return '<option value="' + esc(d.path) + '">' + esc(d.label) + '</option>';
		}).join('');
		html += '<option value="__custom__">自定义目录…</option>';
		sel.innerHTML = html;
		if (selected) {
			var found = false;
			$all('option', sel).forEach(function (o) { if (o.value === selected) found = true; });
			sel.value = found ? selected : '__custom__';
		}
	}

	function dirValue(prefix) {
		var sel = $('#' + prefix + '-dir');
		var custom = $('#' + prefix + '-dir-custom');
		if (!sel) return '';
		if (sel.value === '__custom__') return (custom && custom.value.trim()) || '';
		return sel.value;
	}

	function syncCustom(prefix) {
		var sel = $('#' + prefix + '-dir');
		var box = $('#' + prefix + '-dir-custom');
		var row = $('#' + prefix + '-custom-row');
		var isCustom = sel && sel.value === '__custom__';
		if (row) row.hidden = !isCustom;
		if (isCustom && box && !box.value) box.value = S.root || '/root/docker-compose';
	}

	/* ------------------------------------------------------------- 新建项目 */

	function openNew() {
		$('#new-name').value = '';
		$('#new-file').value = 'docker-compose.yml';
		$('#new-tpl').value = 'blank';
		$('#new-content').value = '';
		$('#new-start').checked = true;
		$('#new-preview').textContent = '';

		loadDirs().then(function (dirs) {
			fillDirSelect($('#new-dir'), dirs, S.root);
			syncCustom('new');
			openModal('dc-modal-new');
			$('#new-name').focus();
		}).catch(function (e) { toast(e.message, 'err'); });
	}

	function newTargetDir() {
		var parent = dirValue('new').replace(/\/+$/, '');
		var name = ($('#new-name').value || '').trim()
			.replace(/[^\w.\-]+/g, '-')
			.replace(/^[-.]+|[-.]+$/g, '')
			.toLowerCase();
		if (!name) return '';
		return parent + '/' + name;
	}

	function updatePreview() {
		var el = $('#new-preview');
		if (!el) return;
		var dir = newTargetDir();
		el.textContent = dir ? '将创建：' + dir + '/' + ($('#new-file').value || 'docker-compose.yml') : '';
	}

	function saveNew() {
		var dir = newTargetDir();
		if (!dir) { toast('请填写项目名称', 'err'); return; }
		var content = $('#new-content').value;
		if (!content.trim()) { toast('请填写 compose 脚本内容', 'err'); return; }
		var file = ($('#new-file').value || 'docker-compose.yml').trim();
		var start = $('#new-start').checked;

		var btn = $('#new-save');
		btn.disabled = true;

		req('POST', 'save', { dir: dir, file: file, content: content, start: start ? '1' : '0' })
			.then(function (j) {
				closeModal('dc-modal-new');
				toast('已保存：' + dir);
				if (j.warning) toast(j.warning, 'warn');
				if (j.job) { openDrawer(dir, file, 'job'); }
				return refresh(true);
			})
			.catch(function (e) { toast(e.message, 'err'); })
			.then(function () { btn.disabled = false; });
	}

	/* ------------------------------------------------------------- 上传项目 */

	function openUpload() {
		$('#up-file').value = '';
		$('#up-name').value = '';
		$('#up-start').checked = true;
		$('#up-list').textContent = '';

		loadDirs().then(function (dirs) {
			fillDirSelect($('#up-dir'), dirs, S.root);
			syncCustom('up');
			openModal('dc-modal-up');
		}).catch(function (e) { toast(e.message, 'err'); });
	}

	function uploadFiles() {
		var input = $('#up-file');
		if (!input.files || !input.files.length) { toast('请先选择 compose 脚本文件', 'err'); return; }

		var base = dirValue('up').replace(/\/+$/, '');
		if (!base) { toast('请选择保存位置', 'err'); return; }

		var name = ($('#up-name').value || '').trim().replace(/[^\w.\-]+/g, '-').replace(/^[-.]+|[-.]+$/g, '').toLowerCase();
		var start = $('#up-start').checked;
		var dir = name ? (base + '/' + name) : base;

		var fd = new FormData();
		if (token()) fd.append('token', token());
		fd.append('dir', base);
		if (name) fd.append('name', name);
		fd.append('start', start ? '1' : '0');
		if (input.files.length === 1) fd.append('file', input.files[0].name);

		for (var i = 0; i < input.files.length; i++) {
			fd.append('files[]', input.files[i], input.files[i].name);
		}

		var btn = $('#up-save');
		btn.disabled = true;
		$('#up-list').textContent = '正在上传…';

		fetch(cfg.api + '?cmd=upload', { method: 'POST', body: fd, credentials: 'same-origin' })
			.then(function (r) { return r.text().then(function (t) { return { r: r, t: t }; }); })
			.then(function (o) {
				var j = null;
				try { j = JSON.parse(o.t); } catch (e) { j = null; }
				if (!j) throw new Error('上传失败（' + o.r.status + '）');
				if (j.ok === false) throw new Error(j.error || '上传失败');
				closeModal('dc-modal-up');
				toast('已上传到：' + j.dir + '（' + (j.saved || []).join(', ') + '）');
				if (j.warning) toast(j.warning, 'warn');
				if (j.job) { openDrawer(j.dir, (arr(j.saved)[0]) || '', 'job'); }
				refresh(true);
			})
			.catch(function (e) {
				$('#up-list').textContent = '';
				toast(e.message, 'err');
			})
			.then(function () { btn.disabled = false; });
	}

	/* ------------------------------------------------------------- 清理 / 删除 */

	function openDel(dir, file, mode) {
		S.del = { dir: dir, file: file || '', mode: mode };

		var isDelete = mode === 'delete';
		$('#del-title').textContent = isDelete ? '删除 Compose 项目' : '清理（停止并移除容器）';
		$('#del-path').textContent = dir;

		$('#del-row-files').hidden = !isDelete;
		$('#del-files').checked = isDelete;
		$('#del-volumes').checked = false;
		$('#del-ok').textContent = isDelete ? '删除' : '开始清理';
		$('#del-ok').className = 'cbi-button ' + (isDelete ? 'cbi-button-remove' : 'cbi-button-apply');

		openModal('dc-modal-del');
	}

	function doDel() {
		var d = S.del;
		var volumes = $('#del-volumes').checked;

		if (d.mode === 'delete') {
			var rmdir = $('#del-files').checked;
			req('POST', 'delete', { dir: d.dir, rmdir: rmdir ? '1' : '0', volumes: volumes ? '1' : '0' })
				.then(function (j) {
					closeModal('dc-modal-del');
					if (j.deleted) { toast('已删除'); return refresh(true); }
					toast('已开始删除…');
					openDrawer(d.dir, d.file, 'job');
				})
				.catch(function (e) { toast(e.message, 'err'); });
		} else {
			closeModal('dc-modal-del');
			runAction(d.dir, 'down', d.file, { volumes: volumes });
		}
	}

	/* ------------------------------------------------------------- 目录浏览 */

	function openBrowse(targetPrefix) {
		S.browse.target = targetPrefix;
		S.browse.path = dirValue(targetPrefix) || S.root || '/';
		browseTo(S.browse.path);
	}

	function browseTo(path) {
		req('GET', 'browse', { path: path }).then(function (j) {
			S.browse.path = j.path;
			$('#brow-path').value = j.path;
			$('#brow-warn').hidden = !!j.writable;

			var rows = [];
			if (j.parent && j.parent !== j.path) {
				rows.push('<div class="dc-brow-row" data-path="' + esc(j.parent) + '"><span class="dc-brow-ico">↩</span><span>上级目录</span></div>');
			}
			(arr(j.dirs)).forEach(function (d) {
				rows.push('<div class="dc-brow-row" data-path="' + esc(d.path) + '"><span class="dc-brow-ico">📁</span><span>' + esc(d.name) + '</span></div>');
			});
			if (!rows.length) rows.push('<div class="dc-brow-row"><span class="dc-hint">该目录下没有子目录</span></div>');

			$('#brow-list').innerHTML = rows.join('');
			openModal('dc-modal-brow');
		}).catch(function (e) { toast(e.message, 'err'); });
	}

	function pickBrowse() {
		var p = $('#brow-path').value.trim();
		if (!p) return;
		var prefix = S.browse.target;
		var sel = $('#' + prefix + '-dir');
		if (sel) sel.value = '__custom__';
		syncCustom(prefix);
		var box = $('#' + prefix + '-dir-custom');
		if (box) box.value = p;
		closeModal('dc-modal-brow');
	}

	/* ------------------------------------------------------------- 事件绑定 */

	function bind() {
		on($('#dc-refresh'), 'click', function () { refresh(); });
		on($('#dc-new'), 'click', openNew);
		on($('#dc-upload'), 'click', openUpload);

		on($('#dc-grid'), 'click', function (ev) {
			var btn = ev.target.closest('button[data-act]');
			if (!btn) return;
			var dir = btn.dataset.dir;
			var file = btn.dataset.file || '';
			var act = btn.dataset.act;

			if (act === 'up' || act === 'stop' || act === 'restart' || act === 'build') {
				btn.disabled = true;
				runAction(dir, act, file).then(function () { btn.disabled = false; }, function () { btn.disabled = false; });
			} else if (act === 'clear') {
				openDel(dir, file, 'clear');
			} else if (act === 'delete') {
				openDel(dir, file, 'delete');
			} else if (act === 'logs') {
				openDrawer(dir, file, 'service');
			} else if (act === 'viewjob') {
				openDrawer(dir, file, 'job');
			} else if (act === 'edit') {
				location.href = cfg.edit + '?dir=' + encodeURIComponent(dir) + '&file=' + encodeURIComponent(file);
			}
		});

		/* 弹窗关闭 */
		$all('[data-close]').forEach(function (el) {
			on(el, 'click', function () {
				var id = el.dataset.close;
				if (id) closeModal(id); else closeAllModals();
			});
		});

		/* 新建 */
		on($('#new-tpl'), 'change', function () {
			var t = TEMPLATES[this.value];
			if (t) $('#new-content').value = t;
			updatePreview();
		});
		on($('#new-name'), 'input', updatePreview);
		on($('#new-file'), 'input', updatePreview);
		on($('#new-dir'), 'change', function () { syncCustom('new'); updatePreview(); });
		on($('#new-browse'), 'click', function () { openBrowse('new'); });
		on($('#new-save'), 'click', saveNew);

		/* 上传 */
		on($('#up-file'), 'change', function () {
			var names = [];
			for (var i = 0; i < this.files.length; i++) {
				names.push(this.files[i].name + '（' + fmtSize(this.files[i].size) + '）');
			}
			$('#up-list').textContent = names.join('，');
			if (this.files.length === 1 && !$('#up-name').value) {
				var base = this.files[0].name.replace(/\.(ya?ml)$/i, '');
				if (base && base !== 'docker-compose' && base !== 'compose') $('#up-name').value = base;
			}
		});
		on($('#up-dir'), 'change', function () { syncCustom('up'); });
		on($('#up-browse'), 'click', function () { openBrowse('up'); });
		on($('#up-save'), 'click', uploadFiles);

		/* 删除 / 清理 */
		on($('#del-ok'), 'click', doDel);

		/* 目录浏览 */
		on($('#brow-list'), 'click', function (ev) {
			var row = ev.target.closest('.dc-brow-row');
			if (!row || !row.dataset.path) return;
			browseTo(row.dataset.path);
		});
		on($('#brow-go'), 'click', function () { browseTo($('#brow-path').value.trim() || '/'); });
		on($('#brow-pick'), 'click', pickBrowse);

		/* 抽屉 */
		on($('#dc-drawer-close'), 'click', closeDrawer);
		$all('#dc-tabs button').forEach(function (b) {
			on(b, 'click', function () { setTab(b.dataset.tab); });
		});
		on($('#dc-log-clear'), 'click', function () {
			$('#dc-log').textContent = '';
		});

		/* 快捷键 esc 关闭 */
		document.addEventListener('keydown', function (ev) {
			if (ev.key === 'Escape') {
				closeAllModals();
				if (!$('#dc-drawer').hidden) closeDrawer();
			}
		});
	}

	/* ------------------------------------------------------------- 编辑器页面 */

	function initEdit(opts) {
		cfg = Object.assign(cfg, opts);

		var qs = new URLSearchParams(location.search);
		S.edit.dir = qs.get('dir') || '';
		S.edit.file = qs.get('file') || 'docker-compose.yml';

		$('#dc-edit-path').textContent = S.edit.dir + ' / ' + S.edit.file;

		var ta = $('#dc-edit-content');
		on(ta, 'keydown', function (ev) {
			if (ev.key === 'Tab') {
				ev.preventDefault();
				var s = this.selectionStart, e = this.selectionEnd;
				this.value = this.value.slice(0, s) + '  ' + this.value.slice(e);
				this.selectionStart = this.selectionEnd = s + 2;
			}
		});
		on(ta, 'input', function () {
			$('#dc-edit-count').textContent = this.value.split('\n').length + ' 行 / ' + this.value.length + ' 字符';
		});

		on($('#dc-edit-save'), 'click', function () { saveEdit(false); });
		on($('#dc-edit-start'), 'click', function () { saveEdit(true); });
		on($('#dc-edit-check'), 'click', checkEdit);
		on($('#dc-edit-reload'), 'click', loadEdit);

		loadEdit();
	}

	function loadEdit() {
		$('#dc-edit-status').textContent = '正在读取…';
		req('GET', 'read', { dir: S.edit.dir, file: S.edit.file }).then(function (j) {
			var ta = $('#dc-edit-content');
			ta.value = j.content || '';
			$('#dc-edit-count').textContent = ta.value.split('\n').length + ' 行 / ' + ta.value.length + ' 字符';
			$('#dc-edit-status').textContent = '已加载';
		}).catch(function (e) {
			$('#dc-edit-status').textContent = '读取失败：' + e.message;
			toast(e.message, 'err');
		});
	}

	function saveEdit(start) {
		var content = $('#dc-edit-content').value;
		$('#dc-edit-status').textContent = '正在保存…';

		req('POST', 'save', {
			dir: S.edit.dir,
			file: S.edit.file,
			content: content,
			start: start ? '1' : '0'
		}).then(function (j) {
			$('#dc-edit-status').textContent = '已保存';
			if (j.warning) {
				toast(j.warning, 'warn');
				$('#dc-edit-status').textContent = '已保存，但启动失败';
				return;
			}
			if (j.job) {
				toast('已保存并开始启动…');
				window.setTimeout(function () { location.href = cfg.list; }, 900);
			} else {
				toast('已保存');
			}
		}).catch(function (e) {
			$('#dc-edit-status').textContent = '保存失败';
			toast(e.message, 'err');
		});
	}

	function checkEdit() {
		$('#dc-edit-status').textContent = '正在校验…';
		req('POST', 'check', { dir: S.edit.dir, file: S.edit.file }).then(function (j) {
			if (j.valid) {
				$('#dc-edit-status').textContent = '校验通过';
				toast('Compose 语法校验通过');
			} else {
				$('#dc-edit-status').textContent = '校验未通过';
				toast('校验未通过：\n' + (j.output || ''), 'err');
			}
		}).catch(function (e) {
			$('#dc-edit-status').textContent = '校验失败';
			toast(e.message, 'err');
		});
	}

	/* ------------------------------------------------------------- 入口 */

	function init(opts) {
		cfg = Object.assign(cfg, opts);
		applyTheme();
		bind();
		refresh();
	}

	window.DockermanCompose = {
		init: init,
		initEdit: initEdit,
		refresh: refresh
	};
})();
