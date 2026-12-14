/**
 * 用 jsdom 对 Compose 前端做冒烟测试：
 *  - 用真实的 compose.htm 结构（去掉 LuCI 标签）建 DOM
 *  - 桩掉 fetch，返回一份项目列表
 *  - 执行 init()，检查卡片渲染、按钮、弹窗、日志抽屉
 */
const fs = require('fs');
const path = require('path');
const os = require('os');
const { JSDOM } = require(path.join(os.tmpdir(), 'dctest-js/node_modules/jsdom'));

const APP = '//oect/Share/workbuddy/luci-app-dockerman/applications/luci-app-dockerman';

let html = fs.readFileSync(path.join(APP, 'luasrc/view/dockerman/compose.htm'), 'utf8');
// 去掉 LuCI 模板标签，模拟渲染结果
html = html.replace(/<%[-+=]?[^%]*?%>/g, '');
html = html.replace(/<%\+header%>/g, '').replace(/<%\+footer%>/g, '');

const dom = new JSDOM(`<!DOCTYPE html><html><body><div class="main">${html}</div></body></html>`, {
  url: 'http://router/cgi-bin/luci/admin/docker/compose',
  runScripts: 'outside-only',
  pretendToBeVisual: true
});

const { window } = dom;
global.window = window;
global.document = window.document;
global.location = window.location;
global.getComputedStyle = window.getComputedStyle.bind(window);
global.setInterval = window.setInterval.bind(window);
global.clearInterval = window.clearInterval.bind(window);
global.FormData = window.FormData;
global.URLSearchParams = window.URLSearchParams;

// 桩 fetch
const LISTS = {
  list: {
    ok: true,
    root: '/root/docker-compose',
    docker: true,
    compose: { ok: true, label: 'docker compose', version: 'Docker Compose version v2.24.0' },
    projects: [
      {
        name: 'immich',
        key: 'immich',
        dir: '/root/docker-compose/immich',
        file: 'docker-compose.yml',
        files: [
          { name: '.env', size: 18, mtime: 0 },
          { name: 'docker-compose.yml', size: 1024, mtime: 0 }
        ],
        status: {
          total: 2, running: 2, state: 'running',
          containers: [
            { name: 'immich_server', service: 'server', state: 'running', status: 'Up 2 hours', image: 'ghcr.io/immich/server' },
            { name: 'immich_db', service: 'database', state: 'running', status: 'Up 2 hours', image: 'postgres:16' }
          ]
        },
        job: { running: false, state: 'done', rc: 0, action: 'up' }
      },
      {
        name: 'alist',
        key: 'alist',
        dir: '/root/docker-compose/alist',
        file: 'compose.yaml',
        files: {},                       // 空数组被 Lua 序列化为 {}，验证兼容
        status: { total: {}, running: 0, state: 'none', containers: {} },
        job: { running: false, state: 'idle' }
      },
      {
        name: 'partial',
        dir: '/root/docker-compose/partial',
        file: 'docker-compose.yml',
        files: [{ name: 'docker-compose.yml', size: 10, mtime: 0 }],
        status: {
          total: 3, running: 1, state: 'partial',
          containers: [
            { name: 'a', service: 'web', state: 'running', status: 'Up' },
            { name: 'b', service: 'worker', state: 'exited', status: 'Exited (0)' },
            { name: 'c', service: 'cron', state: 'exited', status: 'Exited (1)' }
          ]
        },
        job: { running: true, state: 'running', action: 'up', action_label: '启动' }
      }
    ]
  },
  dirs: { ok: true, root: '/root/docker-compose', dirs: [{ path: '/root/docker-compose', label: '/root/docker-compose（Compose 根目录）' }] },
  browse: { ok: true, path: '/root', parent: '/', writable: true, dirs: [{ name: 'docker-compose', path: '/root/docker-compose' }] }
};

const calls = [];
global.fetch = window.fetch = function (url) {
  calls.push(url);
  const cmd = (url.match(/cmd=([a-z]+)/) || [])[1];
  const body = LISTS[cmd] || { ok: true };
  return Promise.resolve({
    ok: true,
    status: 200,
    text: () => Promise.resolve(JSON.stringify(body))
  });
};

// 加载 compose.js
const js = fs.readFileSync(path.join(APP, 'htdocs/luci-static/resources/dockerman/compose.js'), 'utf8');
window.eval(js);

let pass = 0, fail = 0;
function check(name, cond, extra) {
  if (cond) { pass++; console.log('  PASS  ' + name); }
  else { fail++; console.log('  FAIL  ' + name + (extra ? '  -> ' + extra : '')); }
}

console.log('\n== 列表页 ==');
check('暴露 DockermanCompose', typeof window.DockermanCompose === 'object');

window.DockermanCompose.init({
  api: '/cgi-bin/luci/admin/docker/compose_api',
  edit: '/cgi-bin/luci/admin/docker/compose_edit',
  list: '/cgi-bin/luci/admin/docker/compose',
  config: '/cgi-bin/luci/admin/docker/config',
  token: 'abc123'
});

// 等待首次刷新完成
setTimeout(() => {
  const doc = window.document;
  const cards = doc.querySelectorAll('#dc-grid .dc-card');
  check('渲染 3 张卡片', cards.length === 3, cards.length);
  check('项目计数', doc.querySelector('#dc-count').textContent === '3', doc.querySelector('#dc-count').textContent);
  check('根目录展示', doc.querySelector('#dc-root').textContent === '/root/docker-compose');

  const first = cards[0];
  check('卡片名称', first.querySelector('.dc-card-name').textContent.includes('immich'),
        first.querySelector('.dc-card-name').textContent);
  check('状态徽标 运行中 2/2', first.querySelector('.dc-badge').textContent.includes('运行中 2/2'),
        first.querySelector('.dc-badge').textContent);
  check('服务标签', first.querySelectorAll('.dc-chip').length === 2);

  const noneCard = Array.from(cards).find(c => c.dataset.dir.endsWith('/alist'));
  check('空 containers={} 兼容', noneCard && noneCard.querySelectorAll('.dc-chip').length === 1,
        noneCard && noneCard.querySelector('.dc-chips').innerHTML);
  check('未创建状态', noneCard.querySelector('.dc-badge').textContent.includes('未创建'),
        noneCard.querySelector('.dc-badge').textContent);

  const runCard = Array.from(cards).find(c => c.dataset.dir.endsWith('/immich'));
  check('运行中显示停止按钮', !!runCard.querySelector('button[data-act="stop"]'));
  check('有构建/清理/日志/编辑/删除按钮',
        ['build', 'clear', 'logs', 'edit', 'delete'].every(a => !!runCard.querySelector(`button[data-act="${a}"]`)));

  const partCard = Array.from(cards).find(c => c.dataset.dir.endsWith('/partial'));
  check('运行中任务提示', !!partCard.querySelector('.dc-jobline'));

  // 打开新建弹窗
  doc.querySelector('#dc-new').click();
  setTimeout(() => {
    check('新建弹窗打开', doc.querySelector('#dc-modal-new').hidden === false);
    const opts = doc.querySelectorAll('#new-dir option');
    check('保存位置选项已填充', opts.length >= 2, Array.from(opts).map(o => o.value).join(','));

    // 输入项目名，检查预览目录
    const nameInput = doc.querySelector('#new-name');
    nameInput.value = 'My App!';
    nameInput.dispatchEvent(new window.Event('input'));
    const preview = doc.querySelector('#new-preview').textContent;
    check('项目名过滤为 my-app', preview.includes('/root/docker-compose/my-app'), preview);

    // 模板选择
    const tpl = doc.querySelector('#new-tpl');
    tpl.value = 'nginx';
    tpl.dispatchEvent(new window.Event('change'));
    check('模板填充', doc.querySelector('#new-content').value.includes('services:'));

    // 关闭
    doc.querySelector('#dc-modal-new .dc-x').click();
    check('弹窗关闭', doc.querySelector('#dc-modal-new').hidden === true);

    // 打开删除弹窗
    runCard.querySelector('button[data-act="delete"]').click();
    check('删除弹窗', doc.querySelector('#dc-modal-del').hidden === false);
    check('删除标题', doc.querySelector('#del-title').textContent.includes('删除'));
    check('删除路径', doc.querySelector('#del-path').textContent === '/root/docker-compose/immich');

    // 清理模式
    doc.querySelector('#del-ok'); // 关闭后再开
    doc.querySelector('#dc-modal-del .dc-x').click();
    runCard.querySelector('button[data-act="clear"]').click();
    check('清理模式隐藏删文件选项', doc.querySelector('#del-row-files').hidden === true);
    doc.querySelector('#dc-modal-del .dc-x').click();

    // 日志抽屉
    runCard.querySelector('button[data-act="logs"]').click();
    setTimeout(() => {
      check('抽屉打开', doc.querySelector('#dc-drawer').hidden === false);
      check('抽屉标题', doc.querySelector('#dc-drawer-title').textContent.includes('/root/docker-compose/immich'));
      check('服务日志已请求', calls.some(u => u.includes('cmd=logs')), calls.join(' | '));

      console.log('\n结果: ' + pass + ' 通过, ' + fail + ' 失败');
      process.exit(fail ? 1 : 0);
    }, 60);
  }, 30);
}, 60);
