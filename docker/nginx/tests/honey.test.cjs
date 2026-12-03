'use strict';

const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const { loadHoneyModel, loadPulse } = require('./harness.cjs');
const v8 = require('./fixtures/honey-v8.json');

const repo = path.resolve(__dirname, '../../..');
const canonicalBank = JSON.parse(fs.readFileSync(
  path.join(repo, 'docker/nginx/tools/honey-profile-bank.json'), 'utf8'
));
const preparedFamilies = new WeakMap();

function close(actual, expected, tolerance = 0.001) {
  assert.ok(Math.abs(actual - expected) <= tolerance,
    `expected ${actual} to be within ${tolerance} of ${expected}`);
}

function geometry() {
  const { baseWalls, highWalls } = v8.glass;
  const roots = v8.spoonRoots;
  return {
    cellCount: 6,
    spoonRoot(x) {
      let i = 0;
      while (i < roots.length - 2 && roots[i + 1].x < x) i++;
      const a = roots[i], b = roots[i + 1];
      return a.y + (b.y - a.y) * (x - a.x) / (b.x - a.x);
    },
    wallsAt(y) {
      const amount = Math.max(0, Math.min(1, (720 - y) / 120));
      return baseWalls.map((value, i) => value + (highWalls[i] - value) * amount);
    }
  };
}

function createModel(api, profileBank, random = () => 0.5) {
  let families = preparedFamilies.get(profileBank);
  if (!families) {
    families = api.readFamilies(profileBank);
    preparedFamilies.set(profileBank, families);
  }
  return api.create({
    families,
    geometry: geometry(),
    initialLevel: 0,
    random
  });
}

function answer(activity) {
  return {
    aggregations: {
      activity: activity === undefined ? undefined : { doc_count: activity },
      current: {
        doc_count: 7,
        slots: { buckets: [] },
        types: { buckets: [] },
        sources: { value: 2 },
        honeypots: { value: 1 }
      },
      previous: { doc_count: 3, slots: { buckets: [] } },
      latest: { value: 1 }
    }
  };
}

test('overview exposes the unmodified activity count as a validated per-minute reading', async () => {
  const result = await loadPulse(answer(10000)).overview('24h');

  assert.ok(result.activity, 'Missing activity reading');
  assert.equal(result.activity.ratePerMinute, 10000);
  assert.equal(result.activity.reason, null);
  assert.equal(result.total, 7);
});

test('zero activity is valid and malformed or unsafe counts remain unknown', async (t) => {
  const pulse = loadPulse(answer(0));
  const zero = await pulse.overview('24h');
  assert.equal(zero.activity.ratePerMinute, 0);
  assert.equal(zero.activity.reason, null);

  for (const value of [null, '100', -1, 0.5, Number.MAX_SAFE_INTEGER + 1]) {
    await t.test(`rejects ${String(value)}`, async () => {
      const invalid = await loadPulse(answer(value)).overview('24h');
      assert.ok(invalid.activity, 'Missing activity reading');
      assert.equal(invalid.activity.ratePerMinute, null);
      assert.ok(invalid.activity.reason);
      assert.equal(invalid.total, 7);
    });
  }

  const missing = await loadPulse(answer(undefined)).overview('24h');
  assert.ok(missing.activity, 'Missing activity reading');
  assert.equal(missing.activity.ratePerMinute, null);
  assert.ok(missing.activity.reason);
  assert.equal(missing.total, 7);
});

test('incomplete Elasticsearch responses cannot report a complete activity count', async (t) => {
  for (const [label, flags] of [
    ['timed out', { timed_out: true }],
    ['failed shards', { _shards: { failed: 1 } }]
  ]) {
    await t.test(label, async () => {
      const partial = Object.assign(answer(5), flags);
      const result = await loadPulse(partial).overview('24h');
      assert.ok(result.activity, 'Missing activity reading');
      assert.equal(result.activity.ratePerMinute, null);
      assert.ok(result.activity.reason);
      assert.equal(result.total, 7);
    });
  }
});

test('minute activity drives the logarithmic fill and an unknown rate holds the level', () => {
  const { model: M, profileBank } = loadHoneyModel();

  assert.equal(M.activityTarget(0), 0);
  assert.equal(M.activityTarget(10000), 1);
  assert.equal(M.activityTarget(100000), 1);
  close(M.approachLevel(0, 1, 8), 1 - Math.exp(-1), 1e-12);
  close(M.approachLevel(1, 0, 35), Math.exp(-1), 1e-12);

  const simulation = createModel(M, profileBank);
  simulation.setRate(10000);
  simulation.step(8);
  close(simulation.frame().level, 1 - Math.exp(-1), 1e-12);
  const held = simulation.frame().level;
  simulation.setRate(null);
  simulation.step(300);
  close(simulation.frame().level, held, 1e-12);
});

test('quiet glass surface matches the v8 meniscus at its base and raised level', () => {
  const { model: M } = loadHoneyModel();

  for (const point of v8.glass.meniscus) {
    close(M.quietSurface(point.x, 0, geometry()), point.y, 0.001);
  }
  for (const point of v8.glass.highMeniscus) {
    close(M.quietSurface(point.x, 1, geometry()), point.y, 0.001);
  }
});

test('a hidden glass stops requesting frames without stopping active tool cells', () => {
  const { model: M, profileBank } = loadHoneyModel();
  const m = createModel(M, profileBank);
  m.setHoney(true);
  m.setRate(10000);
  m.attack(true, 1);
  m.step(2);
  m.setHoney(false);
  assert.equal(m.frame().busy, false);
  m.setCellActive(0, true);
  m.step(0.1);
  assert.equal(m.frame().busy, true);
  assert.ok(m.frame().cells[0].fill > 0);
  m.setHoney(true);
  assert.equal(m.frame().spoon.lobes.some(lobe => lobe.state !== 'rest'), false);
});

test('first valid reading initializes the glass and new attacks from known sources drip too', () => {
  const { model: M, profileBank } = loadHoneyModel();
  const m = M.create({ families: M.readFamilies(profileBank), geometry: geometry() });
  m.setRate(null);
  m.setRate(10000);
  assert.equal(m.frame().level, 1);
  m.setHoney(true);
  m.attack(false, 0.85);
  assert.equal(m.frame().spoon.lobes.reduce((n, lobe) => n + lobe.pending, 0), 1);
});

test('model creation rejects spoon geometry that cannot produce an attachment root', () => {
  const { model: M, profileBank } = loadHoneyModel();
  const invalidGeometry = geometry();
  invalidGeometry.spoonRoot = () => NaN;

  assert.throws(() => M.create({
    families: M.readFamilies(profileBank),
    geometry: invalidGeometry,
    random: () => 0.5
  }), /spoon root/i);
});

test('spoon growth and pinch-off preserve the v8 profile through the detached fall', () => {
  const { model: M, profileBank } = loadHoneyModel();
  const simulation = createModel(M, profileBank);
  simulation.setHoney(true);
  simulation.attack(true, 1);
  assert.equal(simulation.frame().level, 0, 'an impulse changed the minute-derived fill level');
  simulation.step(0);

  for (const [index, sample] of v8.spoonTimeline.samples.slice(0, 2).entries()) {
    simulation.step(index === 0 ? 0.2 : 0.3);
    const lobe = simulation.frame().spoon.lobes.find(item => item.state === sample.state);
    assert.ok(lobe, `missing ${sample.state} spoon body`);
    assert.equal(lobe.family, v8.spoonTimeline.family);
    close(lobe.x, v8.spoonTimeline.x);
    close(lobe.body.top, sample.body.top);
    close(lobe.body.length, sample.body.length, 0.002);
    close(lobe.body.width, sample.body.width, 0.002);
  }
  assert.equal(simulation.frame().spoon.falls.length, 0, 'a contact started before pinch-off');

  let elapsed = 0;
  while (!simulation.frame().spoon.falls.length && elapsed < 20) {
    simulation.step(1 / 120);
    elapsed += 1 / 120;
  }
  const detached = simulation.frame().spoon;
  assert.ok(detached.falls.length, 'the attached body never pinched off');
  assert.equal(detached.lobes.some(lobe => lobe.state === 'tail'), true);
  assert.equal(detached.falls[0].family, v8.spoonTimeline.family);
  assert.ok(detached.falls[0].body.length > 0);

  let contactElapsed = 0;
  while (simulation.frame().spoon.falls.length &&
      !simulation.frame().spoon.falls[0].hit && contactElapsed < 20) {
    simulation.step(1 / 120);
    contactElapsed += 1 / 120;
  }
  const contact = simulation.frame().spoon.falls[0];
  assert.ok(contact && contact.hit, 'the detached body never contacted the glass');
  close(contact.body.top, v8.glass.contact.top, 0.01);
  close(contact.body.length, v8.glass.contact.length, 0.01);
  close(contact.hit.h, v8.glass.contact.hit.height, 1e-8);
  close(contact.hit.w, v8.glass.contact.hit.width, 0.01);
});

test('spoon portion size stays variable but independent of position and event bundling', () => {
  const { model: M, profileBank } = loadHoneyModel();
  const means = [];

  for (const count of [1, 12]) {
    for (const x of [430, 510, 640]) {
      const samples = [];
      for (let trial = 0; trial < 120; trial++) {
        let calls = 0;
        let seed = 120226 + trial * 7919 + count * 17 + x;
        const random = () => {
          calls++;
          if (calls <= count * 3) return 0.5;
          if (calls === count * 3 + 1) return (x - 428) / 232;
          seed = (1664525 * seed + 1013904223) >>> 0;
          return seed / 4294967296;
        };
        const simulation = createModel(M, profileBank, random);
        simulation.setHoney(true);
        for (let i = 0; i < count; i++) simulation.attack(true, 1);
        simulation.step(0);
        const lobe = simulation.frame().spoon.lobes.find(item => Math.abs(item.x - x) < 1e-8);
        assert.ok(lobe, `missing spoon lobe at x=${x}`);
        assert.ok(lobe.portionRadius >= 12.8 && lobe.portionRadius <= 14.8);
        samples.push(lobe.portionRadius);
      }
      samples.sort((a, b) => a - b);
      assert.ok(samples[108] / samples[12] > 1.08, 'portion sizes lost their random spread');
      const mean = samples.reduce((sum, value) => sum + value, 0) / samples.length;
      const reference = v8.portionGroups.find(group => group.x === x && group.count === count);
      assert.ok(Math.abs(mean - reference.portionRadiusMean) / reference.portionRadiusMean < 0.05,
        'portion size distribution diverges from the v8 reference');
      means.push(mean);
    }
  }

  assert.ok(Math.max(...means) / Math.min(...means) < 1.05,
    'portion size mean varies with attachment position or bundled attacks');
});

test('glass contacts raise the surface without a depression and settle after activity stops', () => {
  const { model: M, profileBank } = loadHoneyModel();
  let seed = 1;
  const simulation = createModel(M, profileBank, () => {
    seed = (1664525 * seed + 1013904223) >>> 0;
    return seed / 4294967296;
  });
  simulation.setHoney(true);
  simulation.setRate(10000);

  let activeReturns = 0;
  for (let frame = 0; frame < 6000; frame++) {
    if (frame < 1200 && frame % 12 === 0) simulation.attack(true, 1);
    if (frame === 1200) simulation.setRate(null);
    simulation.step(0.05);
    const state = simulation.frame();
    assert.ok(state.spoon.lobes.filter(lobe => lobe.state === 'grow').length <= 3);
    assert.ok(state.spoon.returns.length <= 1);
    activeReturns = Math.max(activeReturns, state.spoon.returns.length);
    for (const x of [250, 410, 544, 790]) {
      assert.ok(state.potSurface(x) <= M.quietSurface(x, state.level, geometry()) + 1e-8,
        'a contact depressed the quiet glass surface');
    }
  }

  const settled = simulation.frame();
  assert.ok(activeReturns <= 1);
  assert.equal(settled.busy, false);
  assert.equal(settled.spoon.falls.length, 0);
  assert.equal(settled.spoon.impacts.length, 0);
  assert.equal(settled.spoon.returns.length, 0);
});

test('compact profile coordinates retain canonical v8 body geometry', () => {
  const { model: M, profileBank } = loadHoneyModel();

  function snapshot(bank) {
    const simulation = createModel(M, bank, () => 0.5);
    simulation.setHoney(true);
    simulation.attack(true, 1);
    simulation.step(0);
    simulation.step(0.5);
    const lobe = simulation.frame().spoon.lobes.find(item => item.state === 'grow');
    assert.ok(lobe);
    return lobe.body;
  }

  const compact = snapshot(profileBank);
  const canonical = snapshot(canonicalBank);
  close(compact.top, canonical.top, 0.0001);
  close(compact.length, canonical.length, 0.0008);
  close(compact.width, canonical.width, 0.0008);
});
