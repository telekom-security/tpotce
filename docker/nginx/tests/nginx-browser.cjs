'use strict';

const assert = require('node:assert/strict');
const fs = require('node:fs');
const test = require('node:test');
const playwright = require('playwright');
const {defaultOverview} = require('./harness.cjs');

test('authenticated image serves the real default WebGL scene', {timeout: 30000}, async (t) => {
  const file = process.env.TPOT_TEST_NGINX_CONFIG;
  assert.ok(file, 'Run docker/_tests/tests/nginx.sh --browser');
  assert.equal(fs.statSync(file).mode & 0o777, 0o600);
  const {baseURL, username, password} = JSON.parse(fs.readFileSync(file, 'utf8'));
  const target = new URL(baseURL);
  assert.equal(target.hostname, '127.0.0.1');
  assert.equal(target.protocol, 'https:');
  const engine = process.env.TPOT_TEST_BROWSER || 'chromium';
  assert.ok(['chromium', 'firefox', 'webkit'].includes(engine));
  const browser = await playwright[engine].launch(engine === 'chromium' ?
    {args: ['--use-angle=swiftshader', '--enable-unsafe-swiftshader']} : {});
  t.after(() => browser.close());
  const page = await browser.newPage({ignoreHTTPSErrors: true,
    httpCredentials: {origin: target.origin, username, password}});
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  await page.route(url => url.origin === target.origin && url.pathname === '/es/logstash-*/_search', route => {
    const body = route.request().postDataJSON();
    return route.fulfill({json: body.aggs.activity ? defaultOverview(800, 1800) :
      {aggregations: {sources: {buckets: []}, sensors: {buckets: []}}}});
  });
  const response = await page.goto(baseURL);
  assert.equal(response.status(), 200);
  await page.waitForSelector('.effect-honey .cluster.honey-ready', {timeout: 10000});
  await page.waitForSelector('#band[data-state="live"]', {timeout: 5000});
  assert.equal(await page.locator('#effect-button .menu-label').innerText(), 'Honey');
  assert.equal(await page.locator('#honey-notice').innerText(), '');
  assert.deepEqual(errors, []);
});
