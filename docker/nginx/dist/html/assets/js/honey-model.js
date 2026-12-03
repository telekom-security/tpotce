(function () {
  'use strict';

  var TPot = window.TPot = window.TPot || {};
  var PROFILE_SAMPLES = 1024;
  var CELL = { target: 0.56, base: 0.13, step: 0.07 };
  var POT = { low: 740, high: 620, rise: 20, span: 18 };
  var FULL_RATE = 10000;
  var CELL_DRIP_X = [31, 67, 143, 179];
  var CELL_EDGE_Y = function (x) { return x <= 105 ? 61 - x * 0.581 : (x - 105) * 0.581; };

  function clamp(value, min, max) {
    return Math.max(min, Math.min(max, value));
  }

  function lerp(a, b, amount) {
    return a + (b - a) * amount;
  }

  function smooth(amount) {
    amount = clamp(amount, 0, 1);
    return amount * amount * (3 - 2 * amount);
  }

  function ease(dt, tau) {
    return 1 - Math.exp(-dt / tau);
  }

  function finite(value) {
    return typeof value === 'number' && Number.isFinite(value);
  }

  function prepareBody(points) {
    if (!Array.isArray(points) || points.length < 3) {
      throw new Error('Invalid computed honey profile');
    }

    var y = [];
    var r2 = [];
    var slope = [];
    for (var i = 0; i < points.length; i++) {
      var point = points[i];
      if (!Array.isArray(point) || point.length !== 2 ||
          !finite(point[0]) || !finite(point[1]) || point[1] < 0 ||
          i > 0 && point[0] <= points[i - 1][0]) {
        throw new Error('Invalid computed honey profile');
      }
      y.push(point[0]);
      r2.push(point[1] * point[1]);
    }

    var count = y.length;
    var top = y[0];
    var bottom = y[count - 1];
    if (!(bottom > top)) throw new Error('Invalid computed honey profile');

    function secant(index) {
      return (r2[index + 1] - r2[index]) / (y[index + 1] - y[index]);
    }

    slope[0] = secant(0);
    slope[count - 1] = secant(count - 2);
    for (var j = 1; j < count - 1; j++) {
      var before = secant(j - 1);
      var after = secant(j);
      slope[j] = before * after <= 0 ? 0 : 2 * before * after / (before + after);
    }

    var curve = new Float32Array(PROFILE_SAMPLES);
    var segment = 0;
    var maxSquaredRadius = 0;
    for (var k = 0; k < count; k++) maxSquaredRadius = Math.max(maxSquaredRadius, r2[k]);
    for (var sample = 0; sample < curve.length; sample++) {
      var z = lerp(top, bottom, sample / (curve.length - 1));
      while (segment < count - 2 && y[segment + 1] < z) segment++;
      var next = segment + 1;
      var width = y[next] - y[segment];
      var u = (z - y[segment]) / width;
      var u2 = u * u;
      var u3 = u2 * u;
      curve[sample] = Math.max(0,
        (2 * u3 - 3 * u2 + 1) * r2[segment] +
        (u3 - 2 * u2 + u) * width * slope[segment] +
        (-2 * u3 + 3 * u2) * r2[next] +
        (u3 - u2) * width * slope[next]);
    }
    return { top: top, bottom: bottom, curve: curve, maxRadius: Math.sqrt(maxSquaredRadius) };
  }

  function readFamilies(rawBank) {
    if (!rawBank || rawBank.schema !== 1 || !Array.isArray(rawBank.families) ||
        rawBank.families.length !== 5) {
      throw new Error('Incomplete honey profile bank');
    }

    var ids = new Set();
    return rawBank.families.map(function (source) {
      if (!source || typeof source.id !== 'string' || ids.has(source.id) ||
          !finite(source.splitTime) || source.splitTime <= 0 ||
          !Array.isArray(source.frames) || !source.frames.length) {
        throw new Error('Invalid honey family');
      }
      ids.add(source.id);

      var family = {
        id: source.id,
        splitTime: source.splitTime,
        pinchBody: prepareBody(source.pinchBody),
        metrics: Object.assign({}, source.metrics),
        frames: []
      };
      var previousTime = -Infinity;
      var splitSeen = false;
      source.frames.forEach(function (frame) {
        if (!frame || !finite(frame.time) || frame.time <= previousTime ||
            !Array.isArray(frame.bodies) ||
            frame.bodies.length !== (frame.time >= family.splitTime ? 2 : 1)) {
          throw new Error('Invalid honey timeline');
        }
        previousTime = frame.time;
        splitSeen = splitSeen || frame.bodies.length === 2;
        family.frames.push({
          time: frame.time,
          bodies: frame.bodies.map(prepareBody)
        });
      });

      family.lastTime = family.frames[family.frames.length - 1].time;
      family.splitIndex = family.frames.findIndex(function (frame) {
        return frame.bodies.length === 2;
      });
      if (!splitSeen || family.lastTime <= family.splitTime || family.splitIndex < 1 ||
          !finite(family.metrics.detachedVolume) || family.metrics.detachedVolume <= 0) {
        throw new Error('Missing free-fall trajectory');
      }
      family.dropRadius = Math.max.apply(null, family.frames.slice(family.splitIndex).map(function (frame) {
        return frame.bodies[1].maxRadius;
      }));
      family.fitLength = Math.max.apply(null, family.frames.slice(0, family.splitIndex).map(function (frame) {
        return frame.bodies[0].bottom;
      }).concat([family.frames[family.splitIndex].bodies[1].bottom]));
      return family;
    });
  }

  function profileAt(family, time, bodyIndex) {
    var frames = family.frames;
    var before = 0;
    var after = frames.length - 1;
    while (after - before > 1) {
      var middle = (before + after) >> 1;
      if (frames[middle].time <= time) before = middle;
      else after = middle;
    }
    if (time >= family.lastTime) before = after;

    var first = frames[before];
    var next = frames[Math.min(before + 1, frames.length - 1)];
    var current = first.bodies[bodyIndex];
    if (!current) throw new Error('Missing honey body: ' + family.id + '/' + bodyIndex);
    var following = next.bodies.length === first.bodies.length ? next.bodies[bodyIndex] :
      first.bodies.length === 1 && bodyIndex === 0 ? family.pinchBody : current;
    var blend = next.time > first.time && following !== current ?
      clamp((time - first.time) / (next.time - first.time), 0, 1) : 0;

    return {
      top: lerp(current.top, following.top, blend),
      bottom: lerp(current.bottom, following.bottom, blend),
      maxRadius: Math.max(current.maxRadius, following.maxRadius),
      radius2: function (t) {
        var position = clamp(t, 0, 1) * (PROFILE_SAMPLES - 1);
        var low = Math.floor(position);
        var high = Math.min(PROFILE_SAMPLES - 1, low + 1);
        var amount = position - low;
        return lerp(
          lerp(current.curve[low], current.curve[high], amount),
          lerp(following.curve[low], following.curve[high], amount),
          blend
        );
      }
    };
  }

  function activityTarget(ratePerMinute) {
    if (!finite(ratePerMinute) || ratePerMinute < 0) {
      throw new TypeError('Activity rate must be a non-negative finite number');
    }
    return clamp(Math.log1p(ratePerMinute) / Math.log1p(FULL_RATE), 0, 1);
  }

  function approachLevel(level, target, dtSeconds) {
    if (!finite(level) || !finite(target) || !finite(dtSeconds) || dtSeconds < 0) {
      throw new TypeError('Invalid honey level input');
    }
    var tau = target > level ? 8 : 35;
    return level + (target - level) * (1 - Math.exp(-dtSeconds / tau));
  }

  function quietSurface(x, level, geometry) {
    if (!finite(x) || !finite(level) || !geometry || typeof geometry.wallsAt !== 'function') {
      throw new TypeError('Invalid honey surface geometry');
    }
    var surfaceY = lerp(POT.low, POT.high, clamp(level, 0, 1));
    var walls = geometry.wallsAt(surfaceY - POT.rise);
    if (!Array.isArray(walls) || walls.length !== 2 || !finite(walls[0]) || !finite(walls[1])) {
      throw new Error('Invalid glass wall geometry');
    }
    var left = Math.exp(-Math.max(0, x - walls[0]) / POT.span);
    var right = Math.exp(-Math.max(0, walls[1] - x) / POT.span);
    return surfaceY - POT.rise * Math.max(left, right);
  }

  function create(options) {
    options = options || {};
    var families = options.families;
    var geometry = options.geometry;
    var random = options.random === undefined ? Math.random : options.random;
    if (!Array.isArray(families) || families.length !== 5 ||
        !geometry || typeof geometry.spoonRoot !== 'function' ||
        typeof geometry.wallsAt !== 'function' ||
        !Number.isInteger(geometry.cellCount) || geometry.cellCount < 0 || geometry.cellCount > 64 ||
        typeof random !== 'function') {
      throw new TypeError('Invalid honey model configuration');
    }

    var initialized = options.initialLevel !== undefined;
    var level = initialized ? options.initialLevel : 0;
    if (!finite(level)) throw new TypeError('Initial honey level must be finite');
    level = clamp(level, 0, 1);

    function spoonRootAt(x) {
      var y = geometry.spoonRoot(x);
      if (!finite(y)) throw new Error('Invalid spoon root geometry');
      return y;
    }

    var rate = null;
    var honey = false;
    var simulationTime = 0;
    var lastRebound = -Infinity;
    var glassImpacts = [];
    var glassReturns = [];
    var spoonFalls = [];
    var spoonMounds = [];
    var cells = [];
    var leanBags = new Map();
    var reference = families.find(function (family) { return family.id === 'inlet-100'; });
    if (!reference) throw new Error('Missing reference honey family');
    var referenceVolume = reference.metrics.detachedVolume;

    function surface(x, impacts) {
      var base = quietSurface(x, level, geometry);
      var amount = (impacts || glassImpacts).reduce(function (sum, hit) {
        return sum + hit.displacement(x);
      }, 0);
      var walls = geometry.wallsAt(lerp(POT.low, POT.high, level) - POT.rise);
      var left = Math.exp(-Math.max(0, x - walls[0]) / POT.span);
      var right = Math.exp(-Math.max(0, walls[1] - x) / POT.span);
      var edge = Math.max(left, right);
      var impact = -22 * Math.expm1(-amount / 22) * (1 - edge);
      return base - impact;
    }

    function playRate(family, time) {
      if (time < family.splitTime) {
        return lerp(3.8, 0.48, smooth((time - family.splitTime + 1.6) / 1));
      }
      return lerp(0.48, 1.05, smooth((time - family.splitTime) / 0.25));
    }

    function contactStyle(kind) {
      var bag = leanBags.get(kind);
      if (!bag || !bag.length) {
        bag = [-1, -1, 0, 1, 1];
        for (var i = bag.length - 1; i > 0; i--) {
          var j = Math.floor(random() * (i + 1));
          var swap = bag[i];
          bag[i] = bag[j];
          bag[j] = swap;
        }
        leanBags.set(kind, bag);
      }
      var side = bag.pop();
      return {
        lean: side ? side * (0.55 + random() * 1.2) : (random() - 0.5) * 0.35,
        power: 1.2 + random() * 1.8,
        foldTime: 0.16 + random() * 0.24,
        spread: 0.85 + random() * 0.4,
        settle: 0.85 + random() * 0.4,
        shoulder: 0.25 + random() * 0.6
      };
    }

    function chooseFamily(drip) {
      var clearance = Math.max(1, drip.available(drip.x) - drip.y - 8);
      var radius;
      var fit;
      if (drip.kind === 'spoon') {
        var band = random();
        var small = band < 0.3 ? 12.8 : band < 0.8 ? 13.4 : 14.1;
        var large = band < 0.3 ? 13.4 : band < 0.8 ? 14.1 : 14.8;
        radius = lerp(small, large, random());
        fit = families.filter(function (family) {
          return family.fitLength * radius / family.dropRadius <= clearance;
        });
      } else {
        var ordered = families.slice().sort(function (a, b) { return a.fitLength - b.fitLength; });
        var median = ordered[2].fitLength;
        drip.actualR = Math.min(drip.R * drip.size, clearance / (median * 1.12));
        fit = families.filter(function (family) {
          return family.fitLength * drip.actualR <= clearance;
        });
      }

      var busy = new Set(drip.peers().filter(function (peer) {
        return peer !== drip && peer.state !== 'rest';
      }).map(function (peer) { return peer.family; }));
      var choices = fit.filter(function (family) {
        return family !== drip.family && !busy.has(family);
      });
      if (!choices.length) choices = fit.filter(function (family) { return family !== drip.family; });
      if (!choices.length) choices = fit;
      if (!choices.length) throw new Error('No honey profile fits the available drop height');
      var family = choices[Math.floor(random() * choices.length)];
      if (drip.kind === 'spoon') drip.actualR = radius / family.dropRadius;
      return family;
    }

    function nextX(drip, peers, min, max, gap) {
      var ranges = [[min, max]];
      var blocked = peers.filter(function (peer) {
        return peer !== drip && peer.state !== 'rest';
      }).map(function (peer) { return peer.x; });
      if (drip.previousX !== undefined) blocked.push(drip.previousX);
      blocked.forEach(function (x) {
        ranges = ranges.flatMap(function (range) {
          var a = range[0], b = range[1], pieces = [];
          if (a < x - gap) pieces.push([a, Math.min(b, x - gap)]);
          if (b > x + gap) pieces.push([Math.max(a, x + gap), b]);
          return pieces;
        });
      });
      var available = ranges.reduce(function (sum, range) { return sum + range[1] - range[0]; }, 0);
      if (available < 0.5) return null;
      var offset = random() * available;
      for (var i = 0; i < ranges.length; i++) {
        var width = ranges[i][1] - ranges[i][0];
        if (offset < width) return ranges[i][0] + offset;
        offset -= width;
      }
      return ranges[ranges.length - 1][1];
    }

    function Drip(options) {
      Object.assign(this, {
        state: 'rest', hold: 0, pending: 0, size: 1, delay: 0,
        raw: null, gain: 0, count: 1
      }, options);
    }
    Drip.prototype.begin = function (count) {
      Object.assign(this, this.anchor);
      this.previousX = this.x;
      this.count = count;
      this.size = Math.min(1.2, 1 + 0.05 * (count - 1));
      this.family = chooseFamily(this);
      this.contact = contactStyle(this.kind);
      this.k = this.visc() * Math.max(0.55, 1 / Math.sqrt(count)) * (0.85 + 0.3 * random());
      this.state = 'grow';
      this.age = 0;
      this.time = 0;
      this.gain = 0;
      this.raw = profileAt(this.family, 0, 0);
      if (this.attach) this.attach(this);
    };
    Drip.prototype.step = function (dt) {
      this.hold -= dt;
      if (this.state === 'rest') {
        var count = this.want(this);
        if (count) this.begin(count);
        return;
      }
      this.age += dt;
      if (this.state === 'grow' && this.abort && this.abort()) {
        this.state = 'fade';
        this.age = 0;
        this.fadeFrom = this.gain;
      }
      if (this.state === 'grow') {
        this.gain = smooth(this.age / (0.5 * this.timeScale * this.k));
        if (this.gain >= 1) {
          this.time += dt * playRate(this.family, this.time) / (this.timeScale * this.k);
        }
        if (this.time >= this.family.splitTime) {
          this.time = this.family.splitTime;
          this.state = 'tail';
          this.fall({
            x: this.x,
            originY: this.y,
            R: this.actualR,
            family: this.family,
            time: this.time,
            k: this.k,
            timeScale: this.timeScale,
            count: this.count,
            size: this.size,
            contact: this.contact
          });
        }
        this.raw = profileAt(this.family, this.time, 0);
      } else if (this.state === 'tail') {
        this.time = Math.min(this.family.lastTime,
          this.time + dt * playRate(this.family, this.time) / (this.timeScale * this.k));
        this.raw = profileAt(this.family, this.time, 0);
        if (this.time >= this.family.lastTime) {
          this.state = 'fade';
          this.age = 0;
          this.fadeFrom = 1;
        }
      } else {
        this.gain = this.fadeFrom * Math.exp(-this.age / (0.22 * this.timeScale * this.k));
        if (this.gain < 0.012) {
          this.gain = 0;
          this.state = 'rest';
          this.raw = null;
        }
      }
    };
    Drip.prototype.body = function () {
      if (!this.raw || this.gain < 0.01) return null;
      var scale = this.actualR * this.gain;
      var raw = this.raw;
      return {
        x: this.x,
        top: this.y + raw.top * scale,
        length: (raw.bottom - raw.top) * scale,
        width: raw.maxRadius * scale,
        radius2: function (t) { return raw.radius2(t) * scale * scale; },
        bend: 0
      };
    };

    function Fall(options) {
      Object.assign(this, options);
      this.raw = profileAt(this.family, this.time, 1);
      this.bottom = this.originY + this.raw.bottom * this.R;
      this.length = (this.raw.bottom - this.raw.top) * this.R;
      this.hit = null;
      this.extra = 0;
      this.v = 0;
      this.age = 0;
      this.bend = this.contact.lean * this.R;
    }
    Fall.prototype.step = function (dt, gravity, surfaceAt, mounds, maxHeight) {
      this.age += dt;
      if (!this.hit) {
        var oldBottom = this.bottom;
        if (this.time < this.family.lastTime) {
          this.time = Math.min(this.family.lastTime,
            this.time + dt * playRate(this.family, this.time) / (this.timeScale * this.k));
          this.raw = profileAt(this.family, this.time, 1);
          this.bottom = this.originY + this.raw.bottom * this.R;
          if (dt > 0) this.v = (this.bottom - oldBottom) / dt;
        } else {
          this.v += gravity * dt;
          this.extra += this.v * dt;
          this.bottom = this.originY + this.raw.bottom * this.R + this.extra;
        }
        this.length = (this.raw.bottom - this.raw.top) * this.R;
        var surfaceY = surfaceAt(this.x);
        if (this.bottom >= surfaceY) {
          this.hit = { x: this.x, h: 0, w: this.R * 1.5, free: false, age: 0 };
          this.contactLength = this.length;
          this.contactBottom = surfaceY;
          if (this.glass) {
            this.impact = new GlassImpact(this.x, this.raw.maxRadius * this.R, this.v, false,
              this.contact, this.family.metrics.detachedVolume / referenceVolume);
            glassImpacts.push(this.impact);
          } else {
            mounds.push(this.hit);
          }
        }
      } else {
        this.hit.age += dt;
        this.v = Math.max(this.vmin, this.v * Math.exp(-dt / 0.18));
        this.bottom += this.v * dt;
        var end = this.raw.maxRadius * this.R * 1.25;
        this.length = lerp(this.contactLength, end,
          ease(Math.max(0, this.hit.age - (this.glass ? 0.045 : 0)),
            this.glass ? 0.34 * this.contact.settle : 0.26));
        var surface = surfaceAt(this.x);
        var top = this.bottom - this.length;
        this.hit.h = Math.max(this.hit.h,
          maxHeight * clamp((this.bottom - this.contactBottom) / Math.max(1, this.contactLength), 0, 1));
        if (this.impact) {
          this.impact.intake = Math.max(this.impact.intake,
            clamp(1 - Math.max(0, surface - top) / this.contactLength, 0, 1));
        }
        var exit = Math.max(surface, surfaceAt(this.x + this.bend), surfaceAt(this.x + this.bend / 2));
        if (top >= exit - 0.25) {
          this.hit.free = true;
          if (this.impact) {
            this.impact.intake = 1;
            this.impact.absorbedAt = this.impact.age;
          }
          return false;
        }
      }
      return true;
    };
    Fall.prototype.body = function () {
      var raw = this.raw;
      var radius = this.R;
      return {
        x: this.x,
        top: this.bottom - this.length,
        length: this.length,
        width: raw.maxRadius * radius,
        radius2: function (t) { return raw.radius2(t) * radius * radius; },
        bendPower: this.contact.power,
        bend: this.hit ? this.bend * smooth(this.hit.age / this.contact.foldTime) : 0
      };
    };

    function GlassImpact(x, radius, velocity, secondary, style, volume) {
      secondary = !!secondary;
      style = style || contactStyle('return');
      volume = volume === undefined ? 1 : volume;
      Object.assign(this, {
        x: x, radius: radius, secondary: secondary, style: style,
        age: 0, intake: 0, absorbedAt: null, launched: false
      });
      this.energy = clamp(velocity / 190, 0.2, 1) * Math.min(1, radius / 12);
      this.mass = clamp(volume * Math.pow(radius / 12, 2), 0.15, 2.5);
      this.skew = style.lean * radius * 0.55;
      this.peak = secondary ? 2.2 + this.energy : (7 + 4 * Math.sqrt(this.mass)) * style.spread;
      this.tau = (secondary ? 0.7 : 1.25 + 0.45 * Math.sqrt(this.mass)) * style.settle;
      this.rebound = !secondary && simulationTime - lastRebound > 6 &&
        velocity > 110 && random() < 0.27;
      this.r = (3.8 + 1.4 * this.energy) * (0.88 + random() * 0.24);
      this.speed = Math.sqrt(2 * 900 * (14 + 12 * random()));
      this.height = 2 * this.r + 8 + random() * 5;
      this.duration = 2 * this.height / this.speed;
      if (this.rebound) lastRebound = simulationTime;
    }
    GlassImpact.prototype.displacement = function (x) {
      var released = this.absorbedAt === null ? 0 : this.age - this.absorbedAt;
      var spread = 1 + 0.8 * ease(this.age, 0.7) + 0.65 * ease(released, 1.1);
      var width = Math.max(4, this.radius) * this.style.spread * spread;
      var centre = this.x + this.skew * 0.25 * this.intake;
      var side = x < centre ? 1 - this.style.lean * 0.12 : 1 + this.style.lean * 0.12;
      var q = (x - centre) / (width * side);
      var core = Math.exp(-q * q);
      var shoulder = this.style.shoulder * 0.32 * Math.exp(-Math.pow((q - 0.72) / 0.48, 2)) +
        (1 - this.style.shoulder) * 0.3 * Math.exp(-Math.pow((q + 0.65) / 0.42, 2));
      var load = (0.18 + 0.82 * this.intake) * ease(this.age, 0.1);
      return this.peak * load * (core + shoulder) * Math.exp(-released / this.tau) / Math.sqrt(spread);
    };
    GlassImpact.prototype.phase = function () {
      return this.absorbedAt === null ? -1 : (this.age - this.absorbedAt - 0.09) / this.duration;
    };
    GlassImpact.prototype.step = function (dt) {
      this.age += dt;
      if (this.rebound && !this.launched && this.phase() >= 1) {
        this.launched = true;
        var x = this.x + this.skew * 0.25;
        glassReturns.push(new ReturnDrop(x, surface(x) - this.height + this.r, this.r, this.speed));
      }
      return this.absorbedAt === null || this.age - this.absorbedAt < Math.max(7, this.tau * 8);
    };
    GlassImpact.prototype.body = function () {
      if (!this.rebound || this.phase() <= 0) return null;
      var u = this.phase();
      var remnant = u >= 1;
      var length = remnant ?
        this.height * 0.55 * (1 - smooth((u - 1) * this.duration / 0.2)) :
        this.height * u * u;
      if (length < 0.4) return null;
      var radius = Math.min(this.r, length * 0.45);
      var x = this.x + this.skew * 0.25;
      var top = surface(x) - length;
      return {
        x: x,
        top: top,
        length: length,
        width: radius * 1.8,
        bend: 0,
        radius2: function (t) {
          var z = t * length;
          if (remnant) return radius * radius * t * t;
          var cap = Math.max(0, radius * radius - Math.pow(z - radius, 2));
          var neck = radius * lerp(0.28, 0.055, smooth(u)) * Math.min(1, z / Math.max(0.1, radius));
          var foot = radius * 1.65 * Math.exp(-(length - z) / 4);
          return (cap + neck * neck + foot * foot) * smooth(t / 0.035);
        }
      };
    };

    function ReturnDrop(x, y, radius, speed) {
      Object.assign(this, {
        x: x, y: y, r: radius, v: -speed, vx: (random() - 0.5) * 28, age: 0,
        hit: false, elongation: 0.08 + random() * 0.1
      });
    }
    ReturnDrop.prototype.step = function (dt) {
      this.age += dt;
      if (this.hit) {
        this.v = Math.max(20, this.v * Math.exp(-dt / 0.08));
        this.y += this.v * dt;
        var surfaceY = surface(this.x);
        var top = this.y - this.r * this.stretch();
        this.impact.intake = Math.max(this.impact.intake,
          clamp(1 - (surfaceY - top) / (2 * this.r), 0, 1));
        if (top >= surfaceY - 0.25) {
          this.impact.intake = 1;
          this.impact.absorbedAt = this.impact.age;
          return false;
        }
        return true;
      }
      this.x += this.vx * dt;
      this.y += this.v * dt + 900 * dt * dt / 2;
      this.v += 900 * dt;
      if (this.v > 0 && this.y + this.r * this.stretch() >= surface(this.x)) {
        this.hit = true;
        this.impact = new GlassImpact(this.x, this.r, this.v, true);
        glassImpacts.push(this.impact);
      }
      return true;
    };
    ReturnDrop.prototype.stretch = function () {
      return 1 + this.elongation * Math.min(1, Math.abs(this.v) / 200);
    };
    ReturnDrop.prototype.body = function () {
      var stretch = this.stretch();
      var length = 2 * this.r * stretch;
      var width = this.r / Math.sqrt(stretch);
      return {
        x: this.x,
        top: this.y - length / 2,
        length: length,
        width: width,
        bend: 0,
        radius2: function (t) { return width * width * Math.max(0, 1 - Math.pow(2 * t - 1, 2)); }
      };
    };

    function stepMounds(mounds, dt, tau, spread, maxWidth) {
      for (var i = 0; i < mounds.length; i++) {
        var mound = mounds[i];
        if (mound.free) {
          mound.h *= Math.exp(-dt / tau);
          mound.w = Math.min(maxWidth, mound.w + dt * spread);
        }
      }
      for (var j = mounds.length - 1; j >= 0; j--) {
        if (mounds[j].free && mounds[j].h < 0.1) mounds.splice(j, 1);
      }
    }

    function moundHeight(x, mounds) {
      return mounds.reduce(function (sum, mound) {
        return sum + mound.h * Math.exp(-Math.pow((x - mound.x) / mound.w, 2));
      }, 0);
    }

    function Cell(index) {
      this.index = index;
      this.on = false;
      this.fill = 0;
      this.collected = 0;
      this.edge = 0;
      this.film = 0;
      this.onTime = 0;
      this.mounds = [];
      this.falls = [];
      this.inflight = 0;
      this.patches = [];
      var cell = this;
      this.drips = CELL_DRIP_X.map(function (x, dripIndex) {
        return new Drip({
          x: x,
          y: CELL_EDGE_Y(x) - 1.5,
          R: 3.5,
          timeScale: 0.38,
          kind: 'cell',
          peers: function () { return cell.drips; },
          visc: function () { return 1; },
          available: function () { return 244 * (1 - CELL.target); },
          delay: [0.12, 0, 0.24, 0.38][dripIndex],
          abort: function () { return !cell.on; },
          want: function (drip) { return cell.want(drip); },
          attach: function (drip) {
            cell.patches.push({
              x: drip.x, y: CELL_EDGE_Y(drip.x) + 0.8,
              owner: drip, strength: 0, releasing: false
            });
          },
          fall: function (options) {
            cell.falls.push(new Fall(Object.assign({}, options, {
              vmin: 25, glass: false, cellIndex: cell.index
            })));
            cell.inflight++;
          }
        });
      });
    }
    Cell.prototype.setOn = function (on) {
      if (on === this.on) return;
      this.on = on;
      this.collected = on ? Math.max(CELL.base, this.fill) : 0;
      if (on) {
        this.onTime = 0;
        this.drips.forEach(function (drip, index) {
          drip.delay = [0.12, 0, 0.24, 0.38][index] + random() * 0.08;
        });
      }
    };
    Cell.prototype.want = function (drip) {
      if (!this.on || this.onTime < drip.delay || drip.hold > 0) return 0;
      if (this.collected + this.inflight * CELL.step >= CELL.target - 0.01) return 0;
      var x = nextX(drip, this.drips, 14, 196, 20);
      if (x === null) return 0;
      drip.anchor = { x: x, y: CELL_EDGE_Y(x) - 1.5 };
      drip.hold = 0.05 + random() * 0.25;
      return 1;
    };
    Cell.prototype.surface = function (x) {
      var centre = 244 - this.fill * 244;
      var edge = 244 - this.edge * 244 - 3 * this.film * this.fill / CELL.target;
      var weight = Math.max(Math.exp(-x / 24), Math.exp(-(210 - x) / 24));
      return centre + (edge - centre) * weight - moundHeight(x, this.mounds);
    };
    Cell.prototype.step = function (dt) {
      if (dt <= 0) return;
      if (this.on) this.onTime += dt;
      this.film += ((this.on ? 1 : 0) - this.film) * ease(dt, this.on ? 0.18 : 0.45);
      this.fill += (this.collected - this.fill) * ease(dt, this.on ? 0.35 : 0.6);
      this.edge += (this.fill - this.edge) * ease(dt, this.fill > this.edge ? 0.3 : 1.25);
      this.drips.forEach(function (drip) { drip.step(dt); });
      var cell = this;
      this.falls = this.falls.filter(function (fall) {
        if (fall.step(dt, 2600, function (x) { return cell.surface(x); }, cell.mounds, 4.5)) return true;
        cell.inflight--;
        if (cell.on) cell.collected = Math.min(CELL.target, cell.collected + CELL.step * fall.size);
        return false;
      });
      stepMounds(this.mounds, dt, 0.8, 16, 26);
      for (var i = 0; i < this.patches.length; i++) {
        var patch = this.patches[i];
        if (patch.owner.state === 'rest' || patch.owner.x !== patch.x || !this.on) patch.releasing = true;
        var target = patch.releasing ? 0 : Math.min(1, patch.owner.gain * 1.3);
        patch.strength += (target - patch.strength) * ease(dt, patch.releasing ? 0.65 : 0.16);
      }
      this.patches = this.patches.filter(function (patch) {
        return !patch.releasing || patch.strength > 0.02;
      });
    };

    for (var cellIndex = 0; cellIndex < geometry.cellCount; cellIndex++) {
      cells.push(new Cell(cellIndex));
    }

    var lobes = [505, 570, 637].map(function (x) {
      var drip;
      drip = new Drip({
        x: x,
        y: spoonRootAt(x),
        R: 12,
        timeScale: 1,
        kind: 'spoon',
        peers: function () { return lobes; },
        visc: function () { return 1; },
        available: function () { return POT.high - 22; },
        want: function (item) {
          if (!honey || item.hold > 0 || item.pending < 1) return 0;
          var next = nextX(item, lobes, 428, 660, 38);
          if (next === null) return 0;
          item.anchor = { x: next, y: spoonRootAt(next) };
          var count = item.pending;
          item.pending = 0;
          return count;
        },
        fall: function (options) {
          spoonFalls.push(new Fall(Object.assign({}, options, { vmin: 30, glass: true })));
        }
      });
      return drip;
    });

    function advance(dt) {
      simulationTime += dt;
      if (honey) {
        lobes.forEach(function (drip) { drip.step(dt); });
        spoonFalls = spoonFalls.filter(function (fall) {
          return fall.step(dt, 900, surface, spoonMounds, 4);
        });
        stepMounds(spoonMounds, dt, 1.5, 14, 68);
        glassReturns = glassReturns.filter(function (drop) { return drop.step(dt); });
        glassImpacts = glassImpacts.filter(function (impact) { return impact.step(dt); });
      }
      cells.forEach(function (cell) { cell.step(dt); });
    }

    function clearSpoon() {
      lobes.forEach(function (drip) {
        drip.state = 'rest';
        drip.pending = 0;
        drip.raw = null;
        drip.gain = 0;
        drip.family = null;
        drip.previousX = undefined;
      });
      spoonFalls = [];
      spoonMounds = [];
      glassImpacts = [];
      glassReturns = [];
    }

    function lobeFrame(drip) {
      return {
        x: drip.x,
        y: drip.y,
        state: drip.state,
        pending: drip.pending,
        family: drip.family ? drip.family.id : null,
        portionRadius: drip.family && drip.kind === 'spoon' ?
          drip.actualR * drip.family.dropRadius : null,
        body: drip.body()
      };
    }

    function fallFrame(fall) {
      return {
        x: fall.x,
        family: fall.family.id,
        body: fall.body(),
        hit: fall.hit && { x: fall.hit.x, h: fall.hit.h, w: fall.hit.w, free: fall.hit.free, age: fall.hit.age }
      };
    }

    function cellFrame(cell) {
      return {
        on: cell.on,
        fill: cell.fill,
        edge: cell.edge,
        film: cell.film,
        drips: cell.drips.map(lobeFrame),
        falls: cell.falls.map(fallFrame),
        patches: cell.patches.map(function (patch) {
          return { x: patch.x, y: patch.y, strength: patch.strength, releasing: patch.releasing };
        }),
        surface: function (x) { return cell.surface(x); }
      };
    }

    return {
      setHoney: function (on) {
        honey = !!on;
        if (!honey) clearSpoon();
      },
      setCellActive: function (index, on) {
        if (!Number.isInteger(index) || index < 0 || index >= cells.length) {
          throw new RangeError('Honey cell index is out of range');
        }
        cells[index].setOn(!!on);
      },
      setRate: function (ratePerMinute) {
        if (ratePerMinute !== null &&
            (!Number.isSafeInteger(ratePerMinute) || ratePerMinute < 0)) {
          throw new TypeError('Activity rate must be a non-negative safe integer or null');
        }
        rate = ratePerMinute;
        if (!initialized && rate !== null) {
          level = activityTarget(rate);
          initialized = true;
        }
      },
      attack: function () {
        if (!honey) return;
        var candidates = lobes.map(function (drip) {
          return drip.pending + (drip.state === 'rest' ? 0 : 0.6) + random() * 0.3;
        });
        var least = candidates.indexOf(Math.min.apply(null, candidates));
        lobes[least].pending++;
      },
      clearQueued: function () {
        lobes.forEach(function (drip) { drip.pending = 0; });
        cells.forEach(function (cell) {
          cell.drips.forEach(function (drip) { drip.pending = 0; });
        });
      },
      clearMotion: function () {
        clearSpoon();
        cells.forEach(function (cell) {
          cell.drips.forEach(function (drip) {
            drip.state = 'rest';
            drip.pending = 0;
            drip.raw = null;
            drip.gain = 0;
            drip.family = null;
          });
          cell.falls = [];
          cell.mounds = [];
          cell.inflight = 0;
          cell.patches = [];
        });
      },
      step: function (dtSeconds) {
        if (!finite(dtSeconds) || dtSeconds < 0) throw new TypeError('Invalid honey step');
        if (rate !== null) {
          level = approachLevel(level, activityTarget(rate), dtSeconds);
        }
        if (dtSeconds === 0) {
          advance(0);
          return;
        }
        var remaining = dtSeconds;
        while (remaining > 0) {
          var dt = Math.min(remaining, 0.05);
          advance(dt);
          remaining -= dt;
        }
      },
      frame: function () {
        var spoon = {
          lobes: lobes.map(lobeFrame),
          falls: spoonFalls.map(fallFrame),
          impacts: glassImpacts.map(function (impact) {
            return {
              x: impact.x, age: impact.age, intake: impact.intake,
              absorbedAt: impact.absorbedAt, rebound: impact.rebound, body: impact.body()
            };
          }),
          returns: glassReturns.map(function (drop) {
            return { x: drop.x, y: drop.y, v: drop.v, body: drop.body() };
          })
        };
        var cellFrames = cells.map(cellFrame);
        var target = rate === null ? level : activityTarget(rate);
        var busy = honey && (Math.abs(level - target) > 0.001 ||
          lobes.some(function (drip) { return drip.pending > 0 || drip.state !== 'rest'; }) ||
          spoonFalls.length > 0 || spoonMounds.length > 0 ||
          glassImpacts.length > 0 || glassReturns.length > 0) ||
          cells.some(function (cell) {
            return cell.drips.some(function (drip) { return drip.state !== 'rest'; }) ||
              cell.falls.length > 0 || cell.mounds.length > 0 || cell.patches.length > 0 ||
              Math.abs(cell.fill - cell.collected) > 0.001 ||
              Math.abs(cell.edge - cell.fill) > 0.001 ||
              Math.abs(cell.film - (cell.on ? 1 : 0)) > 0.001;
          });
        return {
          level: level,
          potSurface: function (x) { return surface(x); },
          spoon: spoon,
          cells: cellFrames,
          busy: busy
        };
      }
    };
  }

  TPot.honeyModel = {
    readFamilies: readFamilies,
    activityTarget: activityTarget,
    approachLevel: approachLevel,
    quietSurface: quietSurface,
    create: create
  };
})();
