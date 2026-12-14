/**
 * Compose 编辑器页面冒烟测试（jsdom）
 */
const fs = require('fs');
const os = require('os');
const path = require('path');
const { JSDOM } = require(path.join(os.tmpdir(), 'dctest-js/node_modules/jsdom'));

const APP = '//oect/Share/workbuddy/luci-app-dockerman/applications/luci-app-dockerman';

let html = fs.readFileSync(path.join(APP, 'luasrc/view/dockerman/compose_edit.htm'), 'utf8');
html = html.replace(/<%[-+=]?[^%]*?%>/g, '');

const dom = new JSDOM(`<!DOCTYPE html><html><body><div class="main">${html}</div></body></html>`, {
  url: 'http://router/cgi-bin/luci/admin/docker/compose_edit?dir=%2Froot%2Fdocker-compose%2Fimmich&file=docker-compose.yml',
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

const CONTENT = 'services:\n  app:\n    image: nginx\n';
const calls = [];
global.fetch = window.fetch = function (url, opts) {
  calls.push({ url: url, body: opts && opts.body ? opts.body.toString() : '' });
  const cmd = (url.match(/cmd=([a-z]+)/) || [])[1];
  let body;
  if (cmd === 'read') body = { ok: true, content: CONTENT, dir: '/root/docker-compose/immich', file: 'docker-compose.yml' };
  else if (cmd === 'save') body = { ok: true, saved: true, started: true, job: 'immich-1' };
  else if (cmd === 'check') body = { ok: true, valid: true, output: '' };
  else body = { ok: true };
  return Promise.resolve({ ok: true, status: 200, text: () => Promise.resolve(JSON.stringify(body)) });
};

window.eval(fs.readFileSync(path.join(APP, 'htdocs/luci-static/resources/dockerman/compose.js'), 'utf8'));

let pass = 0, fail = 0;
function check(name, cond, extra) {
  if (cond) { pass++; console.log('  PASS  ' + name); }
  else { fail++; console.log('  FAIL  ' + name + (extra ? '  -> ' + extra : '')); }
}

console.log('\n== 编辑器页 ==');
window.DockermanCompose.initEdit({
  api: '/cgi-bin/luci/admin/docker/compose_api',
  list: '/cgi-bin/luci/admin/docker/compose',
  token: 'tk'
});

setTimeout(() => {
  const doc = window.document;
  const ta = doc.querySelector('#dc-edit-content');
  check('路径展示', doc.querySelector('#dc-edit-path').textContent.includes('/root/docker-compose/immich'),
        doc.querySelector('#dc-edit-path').textContent);
  check('内容已加载', ta.value === CONTENT, JSON.stringify(ta.value));
  check('字符统计', doc.querySelector('#dc-edit-count').textContent.includes('4 行'),
        doc.querySelector('#dc-edit-count').textContent);

  // Tab 插入两个空格
  ta.value = 'ab';
  ta.selectionStart = ta.selectionEnd = 1;
  ta.dispatchEvent(new window.KeyboardEvent('keydown', { key: 'Tab', bubbles: true }));
  check('Tab 插入两空格', ta.value === 'a  b', JSON.stringify(ta.value));

  // 校验
  doc.querySelector('#dc-edit-check').click();
  setTimeout(() => {
    check('校验请求发出', calls.some(c => c.url.includes('cmd=check')));
    check('校验状态文本', doc.querySelector('#dc-edit-status').textContent === '校验通过',
          doc.querySelector('#dc-edit-status').textContent);

    // 保存
    doc.querySelector('#dc-edit-save').click();
    setTimeout(() => {
      const saveCall = calls.find(c => c.url.includes('cmd=save'));
      check('保存请求发出', !!saveCall);
      check('保存携带内容', saveCall && saveCall.body.includes('content=') && saveCall.body.includes('start=0'), saveCall && saveCall.body.slice(0, 100));
      check('保存携带 token', saveCall && saveCall.body.includes('token=tk'));
      check('保存状态文本', doc.querySelector('#dc-edit-status').textContent === '已保存',
            doc.querySelector('#dc-edit-status').textContent);

      console.log('\n结果: ' + pass + ' 通过, ' + fail + ' 失败');
      process.exit(fail ? 1 : 0);
    }, 40);
  }, 40);
}, 60);
