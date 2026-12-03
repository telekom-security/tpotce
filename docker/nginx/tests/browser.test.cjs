'use strict';

const assert = require('node:assert/strict');
const test = require('node:test');
const playwright = require('playwright');
const { startBrowserHarness, defaultOverview } = require('./harness.cjs');

let harness;
test.beforeEach(async () => {
  if (harness) return;
  const engine = process.env.TPOT_TEST_BROWSER || 'chromium';
  assert.ok(['chromium', 'firefox', 'webkit'].includes(engine), `Unknown browser: ${engine}`);
  harness = await startBrowserHarness(playwright[engine]);
});
test.after(async () => {
  if (harness) await harness.close();
});

async function openPage(options = {}) {
  const page = await harness.browser.newPage();
  page.setDefaultTimeout(10000);
  if (options.reduced) await page.emulateMedia({ reducedMotion: 'reduce' });
  if (options.noWebGL) {
    await page.addInitScript(() => {
      const getContext = HTMLCanvasElement.prototype.getContext;
      HTMLCanvasElement.prototype.getContext = function (type, ...args) {
        return type === 'webgl2' ? null : getContext.call(this, type, ...args);
      };
    });
  }
  const response = await page.goto(`${harness.url}/fixture.html`, { waitUntil: 'domcontentloaded' });
  assert.equal(await response.headerValue('content-security-policy'), harness.contentSecurityPolicy);
  await page.waitForFunction(() => window.honeyScene !== undefined || window.honeyError !== undefined);
  assert.ok(await page.evaluate(() => window.honeyScene),
    `HoneyScene was not created: ${await page.evaluate(() => window.honeyError)}`);
  return page;
}

async function openLandingPage(options = {}) {
  const page = await harness.browser.newPage(options.device);
  page.setDefaultTimeout(10000);
  if (options.prepare) await options.prepare(page);
  if (options.observe) await page.addInitScript(() => {
    document.addEventListener('DOMContentLoaded', () => {
      const prototype = TPot.HoneyScene.prototype;
      const attack = prototype.attack;
      const layout = prototype.layout;
      prototype.layout = function () {
        window.observedScene = this;
        return layout.call(this);
      };
      window.observedAttacks = 0;
      prototype.attack = function (...args) {
        window.observedAttacks++;
        return attack.apply(this, args);
      };
    });
  });
  if (options.reduced) await page.emulateMedia({ reducedMotion: 'reduce' });
  await page.addInitScript((storedEffect) => {
    if (storedEffect === null) localStorage.removeItem('tpot.effect');
    else localStorage.setItem('tpot.effect', storedEffect);
  }, options.savedEffect === undefined ? null : options.savedEffect);
  const response = await page.goto(`${harness.url}/${options.search || ''}`, { waitUntil: 'domcontentloaded' });
  assert.equal(await response.headerValue('content-security-policy'), harness.contentSecurityPolicy);
  await page.waitForFunction(() => {
    const band = document.getElementById('band');
    return band && band.getAttribute('data-state') !== 'wait';
  });
  assert.ok(harness.overviewRequests() > 0, 'The landing page did not reach the controlled overview endpoint');
  return page;
}

test('the real landing page defaults to Honey but preserves saved Comb and Network choices', async (t) => {
  harness.setOverviewResponses([]);
  for (const [savedEffect, expected] of [[null, 'honey'], ['comb', 'comb'], ['net', 'net']]) {
    await t.test(savedEffect || 'no saved choice', async () => {
      const page = await openLandingPage({ reduced: true, savedEffect });
      const state = await page.evaluate(() => ({
        effects: [...document.body.classList].filter(name => name.indexOf('effect-') === 0),
        stored: localStorage.getItem('tpot.effect'),
        label: document.querySelector('#effect-button .menu-label').textContent,
        checked: [...document.querySelectorAll('#effect-list [role="menuitemradio"]')]
          .filter(item => item.getAttribute('aria-checked') === 'true')
          .map(item => item.dataset.value)
      }));
      assert.deepEqual(state.effects, [`effect-${expected}`]);
      assert.equal(state.stored, savedEffect);
      assert.equal(state.label, expected === 'net' ? 'Network' : expected[0].toUpperCase() + expected.slice(1));
      assert.deepEqual(state.checked, [expected]);
      await page.close();
    });
  }
});

test('real tool links reveal the WebGL honey and keyboard focus fills a cell', async (t) => {
  harness.setOverviewResponses([defaultOverview(65, 900)]);
  const page = await openLandingPage({observe: true});
  t.after(() => page.close());
  const root = page.locator('.cluster');
  await root.locator('canvas').waitFor();
  await page.waitForFunction(() => document.querySelector('.cluster').classList.contains('honey-ready'));
  const first = root.locator('a').first();
  await first.focus();
  await page.waitForFunction(() => window.observedScene.model.frame().cells[0].fill > 0.01);
  const popup = page.waitForEvent('popup');
  await first.press('Enter');
  const tool = await popup;
  assert.equal(new URL(tool.url()).pathname, '/map/');
  await tool.close();
  const modified = page.context().waitForEvent('page');
  await first.click({modifiers: ['ControlOrMeta']});
  const tab = await modified;
  await tab.waitForURL('**/map/');
  await tab.close();
  const result = await page.evaluate(() => {
    const root = document.querySelector('.cluster');
    const cell = root.querySelector('.cell-in');
    const canvas = root.querySelector('canvas');
    return [getComputedStyle(cell).backgroundColor, getComputedStyle(canvas).pointerEvents,
      Math.abs(canvas.getBoundingClientRect().width - root.getBoundingClientRect().width),
      canvas.getContext('webgl2') !== null, root.querySelectorAll('a[href][target="_blank"]').length];
  });

  assert.deepEqual(result, ['rgba(0, 0, 0, 0)', 'none', 0, true, 6]);
});

async function openIntro(t, effect, {viewport, search = ''} = {}) {
  harness.setOverviewResponses([]);
  const page = await harness.browser.newPage({viewport});
  t.after(() => page.close());
  const at = Date.UTC(2025, 0, 1);
  await page.clock.install({time:new Date(at)});
  await page.clock.pauseAt(new Date(at + 1000));
  await page.addInitScript(choice => {
    if (choice) localStorage.setItem('tpot.effect', choice);
    let seed = 31;
    Math.random = () => (seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0) / 4294967296;
  }, effect);
  await page.goto(harness.url + search);
  return page;
}

async function backdropPixels(page) {
  return page.locator('#backdrop').evaluate(canvas => {
    const data = canvas.getContext('2d').getImageData(0, 0, canvas.width, canvas.height).data;
    let lit = 0, magenta = 0, light = 0;
    for (let i = 0; i < data.length; i += 4) {
      if (data[i + 3] < 15) continue;
      lit++;
      if (data[i] > 170 && data[i + 1] < 60) magenta++;
      if (data[i + 1] > 140) light++;
    }
    return {lit, magenta, light};
  });
}

async function changeMotion(page, reducedMotion) {
  // The fake animation clock does not deliver Chromium's native media-query change.
  await page.evaluate(() => {
    window.motionChanged = new Promise(resolve =>
      matchMedia('(prefers-reduced-motion: reduce)').addEventListener('change', () => resolve(), {once:true}));
  });
  await page.emulateMedia({reducedMotion});
  await page.evaluate(() => window.motionChanged);
}

test('Honey and Comb open with the same wave, only replayed by deliberate selection', async (t) => {
  const page = await openIntro(t, null);
  const choose = name => page.locator(`#effect-list [data-value="${name}"]`).evaluate(b => b.click());
  async function wave() {
    await page.clock.runFor(450);
    const partial = await backdropPixels(page);
    assert.ok(partial.magenta > 20, 'a visible magenta front leaves the logo');
    await page.clock.runFor(1000);
    const full = await backdropPixels(page);
    assert.equal(full.magenta, 0);
    assert.ok(full.lit > partial.lit, 'the wave reveals the rest of the honeycomb');
  }
  await wave();
  await choose('comb');
  await wave();
  await changeMotion(page, 'reduce');
  await changeMotion(page, 'no-preference');
  await page.clock.runFor(400);
  assert.equal((await backdropPixels(page)).magenta, 0, 'motion settings do not replay');
  await choose('honey');
  await page.clock.runFor(250);
  assert.ok((await backdropPixels(page)).magenta > 0);
  await page.evaluate(() => {
    window.dispatchEvent(new PageTransitionEvent('pagehide', {persisted:true}));
    window.dispatchEvent(new PageTransitionEvent('pageshow', {persisted:true}));
    window.dispatchEvent(new Event('resize'));
  });
  await page.clock.runFor(250);
  assert.equal((await backdropPixels(page)).magenta, 0, 'tab return and resize do not replay');
  await changeMotion(page, 'reduce');
  await choose('comb');
  await page.clock.runFor(250);
  assert.equal((await backdropPixels(page)).magenta, 0);
});

test('saved Network opens with light on the net but does not replay on motion changes', async (t) => {
  const page = await openIntro(t, 'net');
  await page.clock.runFor(450);
  assert.ok((await backdropPixels(page)).light > 0, 'there is a travelling signal before any attack');
  await changeMotion(page, 'reduce');
  await page.clock.runFor(40);
  const still = await backdropPixels(page);
  assert.ok(still.lit > 0);
  assert.equal(still.light, 0);
  await changeMotion(page, 'no-preference');
  await page.clock.runFor(450);
  assert.equal((await backdropPixels(page)).light, 0);
});

test('slow first-time graphics setup cannot use up the Honey wave before it is drawn', async (t) => {
  const page = await openIntro(t, null);
  await page.clock.runFor(80);
  await page.clock.fastForward(5000);
  await page.clock.runFor(220);
  assert.ok((await backdropPixels(page)).magenta > 20);
  await page.clock.runFor(1400);
  assert.equal((await backdropPixels(page)).magenta, 0);
});

for (const [layout, width, height, search] of [
  ['short viewport', 667, 375, ''], ['initial kiosk', 1024, 768, '/?kiosk']
]) {
  test(`Network emits from the visible logo direction on ${layout}`, async (t) => {
    const page = await openIntro(t, 'net', {viewport:{width,height}, search});
    await page.clock.runFor(80);
    const nearLogo = await page.evaluate(() => {
      const {x,y} = TPot.centreOf(document.querySelector('.logo'));
      const c = document.querySelector('#backdrop'), cx = Math.max(0,Math.min(c.width,x)), cy = Math.max(0,Math.min(c.height,y));
      const p = c.getContext('2d').getImageData(0,0,c.width,c.height).data;
      for (let i=0; i<p.length; i+=4) {
        if (p[i+1]>140 && p[i+3]>35 && Math.hypot((i/4)%c.width-cx,Math.floor(i/4/c.width)-cy)<110) return true;
      }
      return false;
    });
    assert.ok(nearLogo, 'a visible signal starts near the displayed logo or its viewport edge');
  });
}

async function selectNetworkLayout(page, points) {
  return page.evaluate(points => {
    const root = TPot.centreOf(document.querySelector('.logo'));
    // Reproducible node positions/velocities for this selection only. All other nodes form an island.
    const random = Math.random;
    let turn = 0;
    Math.random = () => {
      const n = Math.floor(turn / 5), field = turn++ % 5, p = points[n];
      if (field === 0) return (p ? root.x + p[0] : 36) / innerWidth;
      if (field === 1) return (p ? root.y + p[1] : 72) / innerHeight;
      return field === 2 ? (p && p[2] || 0) : 0.5;
    };
    try { document.querySelector('#effect-list [data-value="net"]').click(); }
    finally { Math.random = random; }
    return root;
  }, points);
}

test('a broken Network link cannot relay the light into a disconnected branch', async (t) => {
  const page = await openIntro(t, null);
  const root = await selectNetworkLayout(page, [[-20,0,.5],[0,15,.5],[20,0,.5],[168,0],[280,0]]);
  await page.clock.runFor(1180);
  const phantom = await page.locator('#backdrop').evaluate((c, r) => {
    const p = c.getContext('2d').getImageData(r.x+185, r.y-10, 160, 20).data;
    return p.some((v,i) => i%4===1 && v>140 && p[i+2]>35);
  }, root);
  assert.equal(phantom, false, 'no outgoing tip when the incoming link broke before arrival');
});

test('Network branches on connected paths, fades in islands and keeps drifting through handover', async (t) => {
  const page = await openIntro(t, null);
  const origin = await selectNetworkLayout(page, [[-20,0], [0,20], [20,0], [145,72], [145,-72]]);
  async function region(x, y, bright) {
    return page.locator('#backdrop').evaluate((canvas, {x,y,bright}) => {
      const data = canvas.getContext('2d').getImageData(Math.round(x)-12, Math.round(y)-9, 25, 19).data;
      for (let i = 0; i < data.length; i += 4) {
        if (data[i+3] > 80 && (!bright || data[i+1] > 140)) return true;
      }
      return false;
    }, {x,y,bright});
  }
  await page.clock.runFor(855);
  for (const sign of [-1, 1]) {
    assert.ok(await region(origin.x+97, origin.y+36*sign, true), 'a light tip halfway along each branch');
  }
  assert.equal(await region(50,72,false), false, 'no invented connection to the island');
  await page.evaluate(() => {
    const path = TPot.hexPath, ctx = document.querySelector('#backdrop').getContext('2d'), clear = ctx.clearRect;
    ctx.clearRect = function (...args) { window.edgeNodes = 0; return clear.apply(this, args); };
    TPot.hexPath = function (context,x,y,r) {
      if (context === ctx && x < 60 && Math.abs(y - innerHeight/2) < 10) window.edgeNodes++;
      return path(context,x,y,r);
    };
    const random = Math.random, values = [0,0,.5,.5,0,.5,.5];
    Math.random = () => values.length ? values.shift() : random();
    try { TPot.effects.net.attack(false, 1); } finally { Math.random = random; }
  });
  await page.clock.runFor(100);
  assert.ok((await backdropPixels(page)).light > 0, 'a real attack did not interrupt the signal');
  assert.equal(await page.evaluate(() => window.edgeNodes), 1, 'one attack adds one edge node');
  await page.clock.runFor(960);
  assert.ok(await region(68,72,false), 'unreachable nodes faded in before handover');
  await page.clock.runFor(100);
  assert.ok(await region(70,72,false), 'the same island continues drifting');
  assert.equal(await page.evaluate(() => window.edgeNodes), 1, 'the attack is not replayed at handover');
  assert.equal((await backdropPixels(page)).light, 0, 'no start signal after handover');
});

test('a missing honey renderer leaves the dashboard and effect choices usable', async (t) => {
  harness.setOverviewResponses([defaultOverview(2, 73)]);
  const page = await harness.browser.newPage();
  t.after(() => page.close());
  await page.route('**/honey-renderer.js', route => route.fulfill({status:404, body:''}));
  await page.goto(harness.url);
  await page.waitForFunction(() => document.getElementById('total').textContent === '73', null, {timeout: 5000});
  assert.match(await page.locator('#honey-notice').textContent(), /unavailable/i);
  assert.ok(await page.locator('.honey-still-static').isVisible());
  await page.locator('#effect-button').click();
  await page.locator('#effect-list [data-value="comb"]').click();
  assert.equal(await page.locator('body').getAttribute('class'), 'effect-comb');
});

test('losing WebGL during an overview does not interrupt the next overview', async (t) => {
  harness.setOverviewResponses([defaultOverview(1, 200), defaultOverview(2, 201), defaultOverview(3, 202)]);
  const page = await openLandingPage({observe: true, search: '?range=1m'});
  t.after(() => page.close());
  await page.waitForFunction(() => !!window.observedScene?.model);
  const errors = [];
  page.on('pageerror', e => errors.push(e.message));
  await page.evaluate(() => {
    const updated = TPot.view.updated;
    TPot.view.updated = function (...args) {
      TPot.view.updated = updated;
      updated.apply(this, args);
      window.observedScene.renderer.gl.getExtension('WEBGL_lose_context').loseContext();
    };
  });
  await page.waitForSelector('.cluster.honey-fallback');
  await page.waitForFunction(() => document.getElementById('total').textContent === '202', null, {timeout:8000});
  assert.deepEqual(errors, []);
});

test('WebGL reconstruction at the same size keeps every image layer at the visible resolution', async (t) => {
  const page = await openPage();
  t.after(() => page.close());
  await page.evaluate(() => honeyScene.setHoney(true));
  await page.emulateMedia({reducedMotion:'reduce'});
  await page.waitForSelector('.honey-fallback');
  await page.emulateMedia({reducedMotion:'no-preference'});
  await page.waitForSelector('.honey-ready');
  const [canvas, base, front] = await page.evaluate(() => {
    const r = honeyScene.renderer;
    return [r.canvas, r.baseCanvas, r.frontCanvas].map(c => [c.width, c.height]);
  });
  assert.deepEqual(base, canvas);
  assert.deepEqual(front, canvas);
});

test('a missing reading holds the visible glass across both static and WebGL modes', async (t) => {
  const page = await openPage();
  t.after(() => page.close());
  await page.evaluate(async () => {
    honeyScene.data({ratePerMinute:10000, receivedAt:performance.now(), staleAfterMs:30000});
    await honeyScene.setHoney(true);
    honeyScene.data({ratePerMinute:null, reason:'Partial result.'});
  });
  await page.emulateMedia({reducedMotion:'reduce'});
  await page.waitForSelector('.honey-fallback');
  await page.locator('.honey-still-dynamic').waitFor();
  await page.emulateMedia({reducedMotion:'no-preference'});
  await page.waitForSelector('.honey-ready');
  assert.equal(await page.evaluate(() => honeyScene.model.frame().level), 1);
});

test('the first interval after Honey becomes available does not replay a burst', async (t) => {
  harness.setOverviewResponses([defaultOverview(1, 1), defaultOverview(1200, 1200), defaultOverview(1200, 1200),
    defaultOverview(10000, 22100)]);
  let release;
  const gate = new Promise(resolve => { release = resolve; });
  const page = await openLandingPage({observe:true, search:'?range=1m', prepare: p =>
    p.route('**/assets/honey/profiles.json', async route => { await gate; await route.continue(); })});
  t.after(() => { release(); return page.close(); });
  await page.waitForFunction(() => document.getElementById('total').textContent === '1,200');
  release();
  await page.waitForSelector('.honey-ready');
  await harness.waitForOverviewRequests(3);
  assert.equal(await page.evaluate(() => window.observedAttacks), 0);
  await page.waitForFunction(() => window.observedAttacks === 40, null, {timeout:15000});
  assert.equal(await page.evaluate(() => window.observedScene.rate), 10000);
});

test('switches reuse the scene; layout follows CSS zoom, fonts, viewport and kiosk', async (t) => {
  harness.setOverviewResponses([]);
  let releaseFonts;
  const gate = new Promise(resolve => { releaseFonts = resolve; });
  const page = await openLandingPage({observe: true, device: {deviceScaleFactor: 2},
    prepare: p => p.route('**/*.woff2', async route => { await gate; await route.continue(); })});
  t.after(() => { releaseFonts(); return page.close(); });
  await page.waitForFunction(() => !!window.observedScene?.model);
  assert.equal(await page.evaluate(() => document.fonts.status), 'loading');
  releaseFonts();
  await page.evaluate(() => document.fonts.ready);
  const changes = await page.evaluate(() => {
    const scene = window.observedScene, renderer = scene.renderer;
    for (let i = 0; i < 100; i++) {
      document.querySelector(`#effect-list [data-value="${i % 2 ? 'honey' : 'net'}"]`).click();
      if (scene.renderer !== renderer || window.observedScene !== scene) return false;
    }
    return true;
  });
  assert.equal(changes, true);
  await page.setViewportSize({width: 390, height: 844});
  await page.evaluate(async () => {
    await document.fonts.ready;
    document.documentElement.style.zoom = '110%';
  });
  await page.keyboard.press('f');
  await page.waitForFunction(() => {
    const scene = window.observedScene, layout = scene.layoutData;
    const c = scene.canvas.getBoundingClientRect(), l = scene.logo.getBoundingClientRect();
    return document.body.classList.contains('kiosk') && Math.abs(layout.width - c.width) < 0.01 &&
      Math.abs(c.left + layout.logo.x + layout.logo.width / 2 - l.left - l.width / 2) <= 0.5 &&
      layout.cells.every((cell, i) => Math.abs(c.left + cell.inner.x -
        document.querySelectorAll('.cell-in')[i].getBoundingClientRect().left) < 0.01);
  });
  assert.ok(await page.evaluate(() => window.observedScene.canvas.width * window.observedScene.canvas.height <= 4000000));
});

test('one tap opens the native tool link at mobile DPR 3', async (t) => {
  harness.setOverviewResponses([]);
  const page = await openLandingPage({device: {hasTouch:true, deviceScaleFactor:3, viewport:{width:390,height:844}}});
  t.after(() => page.close());
  await page.waitForSelector('.cluster.honey-ready');
  const popup = page.waitForEvent('popup');
  await page.locator('.cell.at-ne').tap();
  const tool = await popup;
  assert.equal(new URL(tool.url()).pathname, '/kibana/');
  await tool.close();
});
test('real page holds the quiet glass on failure and uses minute activity across ranges', async (t) => {
  harness.setOverviewResponses([defaultOverview(10000, 300100), defaultOverview(10000, 10110),
    {status: 503}, defaultOverview(0, 500)]);
  const page = await openLandingPage({ reduced: true });
  t.after(() => page.close());
  const path = page.locator('#honey-surface');
  const change = async value => {
    await page.locator('#range-button').click();
    await page.locator(`#range-list [data-value="${value}"]`).click();
  };
  await page.waitForFunction(() => document.querySelector('.cluster').classList.contains('honey-data-ready'));
  const high = await path.getAttribute('d');
  assert.doesNotMatch(high, /NaN|object|undefined/i);
  await change('1h');
  await page.waitForFunction(() => document.querySelector('#total').textContent === '10,110');
  assert.equal(await path.getAttribute('d'), high);
  await change('1m');
  await page.waitForFunction(() => document.querySelector('#band').dataset.state === 'down');
  assert.equal(await path.getAttribute('d'), high);
  assert.ok(await page.locator('#honey-notice').textContent());
  await change('24h');
  await page.waitForFunction(previous => document.querySelector('#honey-surface').getAttribute('d') !== previous, high);
});

test('Reduced Motion follows activity but never dispatches impulses, including after a failure or BFCache', async (t) => {
  const first = defaultOverview(1, 200);
  first.aggregations.current.slots.buckets[0].doc_count = 199;
  const burst = defaultOverview(10000, 20200);
  const recovered = defaultOverview(500, 30000);
  harness.setOverviewResponses([first, burst, {status: 503}, recovered, defaultOverview(500, 50000)]);
  const page = await openLandingPage({ reduced: true, observe: true, search: '?range=1m' });
  t.after(() => page.close());
  const impulses = () => page.evaluate(() => window.observedAttacks);
  await page.waitForFunction(() => document.querySelector('.cluster').classList.contains('honey-data-ready'));
  const low = await page.locator('#honey-surface').getAttribute('d');
  assert.equal(await impulses(), 0);
  await page.clock.install();
  await harness.waitForOverviewRequests(2);
  await page.waitForFunction(before => document.querySelector('#honey-surface').getAttribute('d') !== before, low);
  assert.notEqual(await page.locator('#honey-surface').getAttribute('d'), low);
  await page.clock.fastForward(4010);
  await page.waitForFunction(() => document.querySelector('#band').dataset.state === 'down');
  await page.clock.fastForward(4010);
  await page.waitForFunction(() => document.querySelector('#band').dataset.state === 'live');
  assert.equal(await impulses(), 0);
  await page.evaluate(() => window.dispatchEvent(new PageTransitionEvent('pagehide', {persisted:true})));
  const held = await page.locator('#honey-surface').getAttribute('d');
  await page.clock.fastForward(16000);
  assert.match(await page.locator('#honey-notice').textContent(), /expired/);
  assert.equal(await page.locator('#honey-surface').getAttribute('d'), held);
  assert.equal(harness.overviewRequests(), 4);
  await page.evaluate(() => window.dispatchEvent(new PageTransitionEvent('pageshow', {persisted:true})));
  await page.waitForFunction(() => document.querySelector('#total').textContent === '50,000');
  assert.equal(await impulses(), 0);
  assert.equal(await page.locator('#honey-notice').textContent(), '');
});

test('superseded range results cannot overwrite the newest response after A to B to A', async (t) => {
  harness.setOverviewResponses([defaultOverview(1, 100),
    {status: 503, delayMs: 1000}, {answer: defaultOverview(0, 999), delayMs: 450},
    defaultOverview(700, 777)]);
  const page = await openLandingPage({reduced:true, search:'?range=1m'});
  t.after(() => page.close());
  await harness.waitForOverviewRequests(2);
  await page.evaluate(() => document.querySelector('#range-list [data-value="24h"]').click());
  await harness.waitForOverviewRequests(3);
  await page.evaluate(() => document.querySelector('#range-list [data-value="1m"]').click());
  await page.waitForFunction(() => document.querySelector('#total').textContent === '777');
  await page.waitForResponse(response => response.status() === 503);
  assert.equal(await page.locator('#band').getAttribute('data-state'), 'live');
  assert.equal(await page.locator('#total').textContent(), '777');
});

test('WebGL failure reports a usable static fallback without blocking tool links', async () => {
  const page = await openPage({ noWebGL: true });
  await page.evaluate(() => window.honeyScene.setHoney(true));
  await page.waitForFunction(() => document.getElementById('cluster').classList.contains('honey-fallback'));

  const result = await page.evaluate(() => ({
    notice: document.getElementById('honey-notice').textContent,
    links: [...document.querySelectorAll('.cell')].map(link => link.getAttribute('href')),
    pointerEvents: getComputedStyle(document.getElementById('honey-scene')).pointerEvents,
    fallbackVisible: getComputedStyle(document.getElementById('honey-still')).display !== 'none'
  }));
  assert.match(result.notice, /webgl/i);
  assert.equal(result.links.length, 6);
  assert.equal(result.links.every(href => href.startsWith('/?tool=')), true);
  assert.equal(result.pointerEvents, 'none');
  assert.equal(result.fallbackVisible, true);
  await page.evaluate(() => honeyScene.data({ratePerMinute:null, reason:'Partial activity result.'}));
  const notices = await page.locator('#honey-notice').textContent();
  assert.match(notices, /webgl/i);
  assert.match(notices, /partial activity/i);
  await page.close();
});

test('missing and malformed profile assets report an accessible static fallback', async (t) => {
  for (const mode of ['missing', 'invalid']) {
    await t.test(mode, async () => {
      harness.setProfileMode(mode);
      const page = await openPage();
      await page.evaluate(() => window.honeyScene.setHoney(true));
      await page.waitForFunction(() => document.getElementById('cluster').classList.contains('honey-fallback'));
      const result = await page.evaluate(() => ({
        notice: document.getElementById('honey-notice').textContent,
        links: document.querySelectorAll('.cell[href]').length
      }));
      assert.match(result.notice, /honig|profil/i);
      assert.equal(result.links, 6);
      await page.close();
    });
  }
});

test('stopping while profiles load cannot reactivate the renderer', async () => {
  harness.setProfileMode('delay');
  const page = await openPage();
  await page.evaluate(() => { window.activation = window.honeyScene.setHoney(true); });
  await harness.waitForProfileRequest();
  await page.evaluate(() => window.honeyScene.setHoney(false));
  await page.evaluate(() => window.activation);
  const result = await page.evaluate(() => ({
    ready: document.getElementById('cluster').classList.contains('honey-ready'),
    fallback: document.getElementById('cluster').classList.contains('honey-fallback')
  }));
  assert.equal(result.ready, false);
  assert.equal(result.fallback, false);
  await page.close();
});

test('Reduced Motion avoids both profile requests and the WebGL renderer', async () => {
  harness.setProfileMode('ok');
  const page = await openPage({ reduced: true });
  await page.evaluate(() => window.honeyScene.setHoney(true));
  await page.waitForFunction(() => document.getElementById('cluster').classList.contains('honey-fallback'));
  assert.equal(harness.profileRequests(), 0);
  assert.equal(await page.evaluate(() => window.honeyScene.renderer), null);
  const result = await page.evaluate(() => ({
    notice: document.getElementById('honey-notice').textContent,
    links: document.querySelectorAll('.cell[href]').length
  }));
  assert.equal(result.notice, '');
  assert.equal(result.links, 6);
  await page.close();
});

test('valid activity updates the still glass level without starting animation', async () => {
  harness.setProfileMode('ok');
  const page = await openPage({ reduced: true });
  assert.equal(await page.locator('#honey-surface').count(), 1);
  await page.evaluate(() => {
    window.honeyScene.setHoney(true);
    window.honeyScene.data({ ratePerMinute: 0, receivedAt: performance.now(), staleAfterMs: 30000 });
  });
  await page.waitForFunction(() => {
    const surface = document.getElementById('honey-surface');
    return surface && surface.getAttribute('d');
  });
  const low = await page.locator('#honey-surface').getAttribute('d');
  await page.evaluate(() => {
    window.honeyScene.data({ ratePerMinute: 10000, receivedAt: performance.now(), staleAfterMs: 30000 });
  });
  await page.waitForFunction((previous) => {
    const surface = document.getElementById('honey-surface');
    return surface && surface.getAttribute('d') && surface.getAttribute('d') !== previous;
  }, low);
  const high = await page.locator('#honey-surface').getAttribute('d');
  assert.notEqual(high, low);
  const still = await page.evaluate(() => ({
    ready: document.getElementById('cluster').classList.contains('honey-data-ready'),
    display: getComputedStyle(document.querySelector('.honey-still-dynamic')).display,
    images: [...document.querySelectorAll('.honey-still-dynamic img')]
      .map(image => image.complete && image.naturalWidth > 0)
  }));
  assert.equal(still.ready, true);
  assert.equal(still.display, 'block');
  assert.deepEqual(still.images, [true, true]);
  assert.equal(await page.evaluate(() => window.honeyScene.renderer), null);
  assert.equal(harness.profileRequests(), 0);
  await page.close();
});

test('context loss falls back and restoration makes at most one new attempt', async () => {
  harness.setProfileMode('ok');
  const page = await openPage();
  await page.evaluate(() => window.honeyScene.setHoney(true));
  await page.waitForFunction(() => document.getElementById('cluster').classList.contains('honey-ready'));
  const before = await page.evaluate(() => {
    const canvas = document.getElementById('honey-scene');
    const gl = canvas.getContext('webgl2');
    const extension = gl.getExtension('WEBGL_lose_context');
    canvas.dispatchEvent(new Event('webglcontextlost', { cancelable: true }));
    return { alpha: gl.getContextAttributes().alpha, preserve: gl.getContextAttributes().preserveDrawingBuffer,
      extension: !!extension };
  });
  await page.waitForFunction(() => document.getElementById('cluster').classList.contains('honey-fallback'));
  assert.equal(before.alpha, true);
  assert.equal(before.preserve, false);
  assert.equal(before.extension, true);
  await page.evaluate(() => document.getElementById('honey-scene').dispatchEvent(new Event('webglcontextrestored')));
  await page.waitForFunction(() => document.getElementById('cluster').classList.contains('honey-ready'));
  assert.equal(harness.profileRequests(), 1);
  await page.close();
});
