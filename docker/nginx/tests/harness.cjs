'use strict';

const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const http = require('node:http');

const repo = path.resolve(__dirname, '../../..');

function loadPulse(answer) {
  const html = path.join(repo, 'docker/nginx/dist/html');
  const pulseSource = fs.readFileSync(path.join(html, 'assets/js/pulse.js'), 'utf8');
  const window = {};
  const fetch = async (url) => {
    if (url === 'assets/queries.json') {
      return {
        ok: true,
        json: async () => JSON.parse(fs.readFileSync(path.join(html, 'assets/queries.json'), 'utf8'))
      };
    }
    return { ok: true, json: async () => answer };
  };
  const context = {
    window,
    fetch,
    URL,
    AbortController,
    Promise,
    setTimeout,
    clearTimeout,
    isFinite,
    Math,
    Number,
    String,
    Array,
    Object,
    JSON
  };

  vm.runInNewContext(pulseSource, context, { filename: 'pulse.js' });
  return window.TPot.pulse;
}

function loadHoneyModel() {
  const html = path.join(repo, 'docker/nginx/dist/html');
  const sourcePath = path.join(html, 'assets/js/honey-model.js');
  assertFileExists(sourcePath, 'Honey model entrypoint is missing');
  const source = fs.readFileSync(sourcePath, 'utf8');
  const window = {};
  const context = {
    window,
    Math,
    Number,
    Object,
    Array,
    JSON,
    Float32Array,
    Map,
    Set,
    Error,
    isFinite
  };
  vm.runInNewContext(source, context, { filename: 'honey-model.js' });
  return {
    model: window.TPot && window.TPot.honeyModel,
    profileBank: JSON.parse(fs.readFileSync(path.join(html, 'assets/honey/profiles.json'), 'utf8'))
  };
}

function assertFileExists(file, message) {
  assert.ok(fs.existsSync(file), message);
}

function startLandingServer({port = 0, overview = () => defaultOverview()} = {}) {
  const html = path.join(repo, 'docker/nginx/dist/html');
  const config = fs.readFileSync(path.join(repo, 'docker/nginx/dist/conf/tpotweb.conf'), 'utf8');
  const policy = config.match(/more_set_headers\s+"(Content-Security-Policy:[^"]+)"/);
  assert.ok(policy, 'Could not read the landing page Content-Security-Policy');
  const index = path.join(html, 'index.html');
  const files = new Map([
    ['/', [index, 'text/html']],
    ['/index.html', [index, 'text/html']],
    ['/fixture.html', [path.join(__dirname, 'fixtures/honey-browser.html'), 'text/html']],
    ['/fixtures/browser.css', [path.join(__dirname, 'fixtures/honey-browser.css'), 'text/css']],
    ['/fixtures/browser-driver.js', [path.join(__dirname, 'fixtures/honey-browser-driver.js'), 'text/javascript']],
    ['/assets/css/tpot.css', [path.join(html, 'assets/css/tpot.css'), 'text/css']],
    ['/assets/fonts/russo-one-v16-latin-regular.woff2', [path.join(html, 'assets/fonts/russo-one-v16-latin-regular.woff2'), 'font/woff2']],
    ['/assets/fonts/atkinson-hyperlegible-next-wght.woff2', [path.join(html, 'assets/fonts/atkinson-hyperlegible-next-wght.woff2'), 'font/woff2']],
    ['/assets/js/hexgrid.js', [path.join(html, 'assets/js/hexgrid.js'), 'text/javascript']],
    ['/assets/js/effect-comb.js', [path.join(html, 'assets/js/effect-comb.js'), 'text/javascript']],
    ['/assets/js/honey-model.js', [path.join(html, 'assets/js/honey-model.js'), 'text/javascript']],
    ['/assets/js/honey-renderer.js', [path.join(html, 'assets/js/honey-renderer.js'), 'text/javascript']],
    ['/assets/js/effect-honey.js', [path.join(html, 'assets/js/effect-honey.js'), 'text/javascript']],
    ['/assets/js/effect-net.js', [path.join(html, 'assets/js/effect-net.js'), 'text/javascript']],
    ['/assets/js/menu.js', [path.join(html, 'assets/js/menu.js'), 'text/javascript']],
    ['/assets/js/pulse.js', [path.join(html, 'assets/js/pulse.js'), 'text/javascript']],
    ['/assets/js/graph.js', [path.join(html, 'assets/js/graph.js'), 'text/javascript']],
    ['/assets/js/view.js', [path.join(html, 'assets/js/view.js'), 'text/javascript']],
    ['/assets/js/app.js', [path.join(html, 'assets/js/app.js'), 'text/javascript']],
    ['/assets/queries.json', [path.join(html, 'assets/queries.json'), 'application/json']],
    ['/assets/icons/favicon.png', [path.join(html, 'assets/icons/favicon.png'), 'image/png']],
    ['/assets/img/telekom-logo-magenta.svg', [path.join(html, 'assets/img/telekom-logo-magenta.svg'), 'image/svg+xml']],
    ['/assets/honey/geometry.json', [path.join(html, 'assets/honey/geometry.json'), 'application/json']],
    ['/assets/honey/profiles.json', [path.join(html, 'assets/honey/profiles.json'), 'application/json']],
    ['/assets/img/tpot-honey-base.svg', [path.join(html, 'assets/img/tpot-honey-base.svg'), 'image/svg+xml']],
    ['/assets/img/tpot-honey-front.svg', [path.join(html, 'assets/img/tpot-honey-front.svg'), 'image/svg+xml']],
    ['/assets/img/tpot-honey-still.svg', [path.join(html, 'assets/img/tpot-honey-still.svg'), 'image/svg+xml']],
    ['/assets/img/logo.webp', [path.join(html, 'assets/img/logo.webp'), 'image/webp']]
  ]);
  let profileMode = 'ok';
  let profileRequests = 0;
  const profileWaiters = [];
  let overviewQueue = [];
  let lastOverview = null;
  let overviewRequestCount = 0;
  let overviewWaiters = [];

  const server = http.createServer((request, response) => {
    const url = new URL(request.url, 'http://127.0.0.1');
    const headers = { 'Content-Security-Policy': policy[1].slice('Content-Security-Policy: '.length) };
    if (url.pathname === '/es/logstash-*/_search' && request.method === 'POST') {
      const chunks = [];
      request.on('data', chunk => chunks.push(chunk));
      request.on('end', () => {
        let body;
        try {
          body = JSON.parse(Buffer.concat(chunks).toString('utf8'));
        } catch (error) {
          response.writeHead(400, headers).end('invalid JSON');
          return;
        }
        if (body.aggs && Object.prototype.hasOwnProperty.call(body.aggs, 'activity')) {
          overviewRequestCount++;
          const waiting = [];
          overviewWaiters.forEach(waiter => {
            if (overviewRequestCount >= waiter.count) waiter.resolve();
            else waiting.push(waiter);
          });
          overviewWaiters = waiting;
          const queued = overviewQueue.length > 0;
          const item = queued ? overviewQueue.shift() : lastOverview || overview(body);
          const answer = Object.prototype.hasOwnProperty.call(item, 'answer') ? item.answer : item;
          if (queued) lastOverview = item;
          const respond = () => {
            if (item.status && item.status !== 200) {
              response.writeHead(item.status, { ...headers, 'Content-Type': 'application/json' })
                .end(JSON.stringify({ error: 'test search failure' }));
              return;
            }
            sendJson(response, headers, answer);
          };
          if (item.delayMs) setTimeout(respond, item.delayMs);
          else respond();
          return;
        }
        sendJson(response, headers, { aggregations: { sources: { buckets: [] }, sensors: { buckets: [] } } });
      });
      return;
    }
    if (url.pathname === '/assets/honey/profiles.json') {
      profileRequests++;
      profileWaiters.splice(0).forEach(resolve => resolve());
      if (profileMode === 'missing') {
        response.writeHead(404, headers).end();
        return;
      }
      if (profileMode === 'invalid') {
        response.writeHead(200, { ...headers, 'Content-Type': 'application/json' })
          .end('{"schema":1,"families":[]}');
        return;
      }
      if (profileMode === 'delay') {
        setTimeout(() => sendFile(response, files.get(url.pathname), headers), 250);
        return;
      }
    }

    const file = files.get(url.pathname);
    if (!file) {
      response.writeHead(404, headers).end();
      return;
    }
    sendFile(response, file, headers);
  });

  function sendFile(response, file, headers) {
    if (!file || !fs.existsSync(file[0])) {
      response.writeHead(404, headers).end();
      return;
    }
    let body;
    try {
      body = fs.readFileSync(file[0]);
    } catch (error) {
      response.writeHead(500, headers).end(String(error.message));
      return;
    }
    response.writeHead(200, { ...headers, 'Content-Type': file[1] });
    response.end(body);
  }

  return new Promise((resolve, reject) => {
    server.once('error', reject);
    server.listen(port, '127.0.0.1', () => {
      resolve({
        url: `http://127.0.0.1:${server.address().port}`,
        contentSecurityPolicy: headersPolicy(policy[1]),
        setProfileMode(mode) {
          profileMode = mode;
          profileRequests = 0;
        },
        setOverviewResponses(responses) {
          overviewQueue = responses.slice();
          lastOverview = null;
          overviewRequestCount = 0;
          overviewWaiters = [];
        },
        overviewRequests() {
          return overviewRequestCount;
        },
        waitForOverviewRequests(count) {
          if (overviewRequestCount >= count) return Promise.resolve();
          return new Promise(resolve => overviewWaiters.push({ count, resolve }));
        },
        profileRequests() {
          return profileRequests;
        },
        waitForProfileRequest() {
          if (profileRequests) return Promise.resolve();
          return new Promise(done => profileWaiters.push(done));
        },
        close() {
          return new Promise((done, fail) => server.close(error => error ? fail(error) : done()));
        }
      });
    });
  });
}

async function startBrowserHarness(browserType) {
  const server = await startLandingServer();
  try {
    const browser = await browserType.launch(browserType.name() === 'chromium' ?
      {args: ['--use-angle=swiftshader', '--enable-unsafe-swiftshader']} : {});
    return {...server, browser, async close() {
      try { await browser.close(); } finally { await server.close(); }
    }};
  } catch (error) {
    await server.close();
    throw error;
  }
}

function defaultOverview(rate = 0, total = 0) {
  const buckets = [{ key: 1800000, doc_count: 0 }, { key: 3600000, doc_count: total }];
  return {
    timed_out: false,
    _shards: { failed: 0 },
    aggregations: {
      activity: { doc_count: rate },
      current: {
        doc_count: total,
        slots: { buckets },
        types: { buckets: [] },
        sources: { value: 0 },
        honeypots: { value: 0 }
      },
      previous: { doc_count: 0, slots: { buckets: [] } },
      latest: { value: null }
    }
  };
}

function sendJson(response, headers, body) {
  response.writeHead(200, { ...headers, 'Content-Type': 'application/json' });
  response.end(JSON.stringify(body));
}

function headersPolicy(value) {
  return value.slice('Content-Security-Policy: '.length);
}

module.exports = { loadPulse, loadHoneyModel, startBrowserHarness, startLandingServer, defaultOverview };
