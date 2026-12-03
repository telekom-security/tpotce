// Network: the drifting net of hexagons of the former landing page, its own code instead of
// particles.js. Every attack flashes a node and adds one at the edge, the pointer pushes nodes away.
(function () {
  'use strict';
  var TPot = window.TPot = window.TPot || {};
  TPot.effects = TPot.effects || {};

  var LINK = 150;           // longest line, CSS pixels
  var DENSITY = 80 / 800;   // nodes per 1000 square pixels, as the former particles_conf.js
  var SPEED = 0.35;         // CSS pixels per frame at 60 fps
  var EXTRA = 40;           // nodes attacks may add on top of the base number
  var INTRO_MS = 1950;

  var env, bd, nodes, base, raf, still, pointer, last, intro, onResize, onMove, onLeave;

  function node(x, y) {
    var a = Math.random() * Math.PI * 2, v = SPEED * (0.4 + Math.random() * 0.8);
    return { x: x, y: y, vx: Math.cos(a) * v, vy: Math.sin(a) * v, r: 1.5 + Math.random() * 4.5,
             flash: 0, fresh: false, added: false };
  }

  function populate() {
    intro = null;
    bd.resize();
    base = Math.round(bd.width * bd.height / 1000 * DENSITY);
    nodes = [];
    for (var i = 0; i < base; i++) nodes.push(node(Math.random() * bd.width, Math.random() * bd.height));
  }

  function distance(a, b) { return Math.hypot(a.x - b.x, a.y - b.y); }

  // Schedule the first signal to reach each node over real links. The logo is a temporary
  // source for at most three nearby nodes; no signal crosses a gap to a disconnected island.
  function signalRoutes() {
    var root = TPot.centreOf(env.logo), order = [];
    root.x = Math.min(bd.width, Math.max(0, root.x));
    root.y = Math.min(bd.height, Math.max(0, root.y));
    var originals = nodes.slice(0, base);
    var routes = originals.map(function () { return { at: Infinity, parent: -1, done: false }; });
    originals.map(function (n, index) { return { index: index, d: distance(root, n) }; })
      .sort(function (a, b) { return a.d - b.d; }).slice(0, 3)
      .forEach(function (seed, rank) { if (!rank || seed.d < LINK) routes[seed.index].at = seed.d; });

    var far = 1;
    for (;;) {
      var index = -1, best = Infinity, j;
      for (j = 0; j < routes.length; j++) {
        if (!routes[j].done && routes[j].at < best) { index = j; best = routes[j].at; }
      }
      if (index < 0) break;
      routes[index].done = true;
      order.push(index);
      far = Math.max(far, best);
      for (j = 0; j < routes.length; j++) {
        if (routes[j].done) continue;
        var d = distance(nodes[index], nodes[j]);
        if (d < LINK && best + d < routes[j].at) {
          routes[j].at = best + d;
          routes[j].parent = index;
        }
      }
    }
    routes.forEach(function (r) { r.at = r.done ? 0.78 * r.at / far : 0.82; });
    return { root: root, routes: routes, order: order };
  }

  function fade(t) {
    t = Math.max(0, Math.min(1, t));
    return t * t * (3 - 2 * t);
  }

  function advanceSignal(t) {
    var graph = intro.graph;
    // Visit parents first: a broken incoming link cannot relay a signal to its children.
    graph.order.forEach(function (i) {
      var r = graph.routes[i], parent = graph.routes[r.parent];
      if (r.blocked || r.reached || t < (parent ? parent.at : 0)) return;
      if (parent && (!parent.reached || distance(nodes[r.parent], nodes[i]) >= LINK)) r.blocked = true;
      else if (t >= r.at) r.reached = true;
    });
  }

  function signals(t, magenta, glass) {
    var ctx = bd.ctx, graph = intro.graph;
    ctx.save();
    ctx.lineCap = 'round';
    graph.order.forEach(function (i) {
      var r = graph.routes[i];
      if (r.blocked || t > r.at + 0.19) return;
      var begin = r.parent < 0 ? 0 : graph.routes[r.parent].at;
      if (t < begin) return;
      var a = r.parent < 0 ? graph.root : nodes[r.parent], b = nodes[i];
      if (r.parent >= 0 && distance(a, b) >= LINK) return;
      var k = Math.min(1, (t - begin) / Math.max(0.008, r.at - begin));
      var f = 1 - fade((t - r.at) / 0.19);
      var x = a.x + (b.x - a.x) * k, y = a.y + (b.y - a.y) * k;
      ctx.beginPath();
      ctx.moveTo(a.x, a.y);
      ctx.lineTo(x, y);
      ctx.lineWidth = 6;
      ctx.strokeStyle = TPot.rgba(magenta, f * 0.2);
      ctx.stroke();
      ctx.lineWidth = 2.1;
      ctx.strokeStyle = TPot.rgba(magenta, f * 0.94);
      ctx.stroke();
      ctx.beginPath();
      ctx.arc(x, y, 0.3 + 2.3 * f, 0, Math.PI * 2);
      ctx.fillStyle = TPot.rgba(glass, f * 0.94);
      ctx.fill();
    });
    ctx.restore();
  }

  function draw(dt) {
    var ctx = bd.ctx, magenta = TPot.color('magenta'), glass = TPot.color('glass');
    bd.clear();
    var i, j, n, m;
    if (!still && dt > 0) {
      for (i = 0; i < nodes.length; i++) {
        n = nodes[i];
        if (pointer) {
          var px = n.x - pointer.x, py = n.y - pointer.y, d2 = px * px + py * py;
          if (d2 < 120 * 120 && d2 > 1) {
            var push = (1 - Math.sqrt(d2) / 120) * 3;
            n.x += px / Math.sqrt(d2) * push;
            n.y += py / Math.sqrt(d2) * push;
          }
        }
        n.x += n.vx * dt;
        n.y += n.vy * dt;
        if (n.x < -10) n.x = bd.width + 10; else if (n.x > bd.width + 10) n.x = -10;
        if (n.y < -10) n.y = bd.height + 10; else if (n.y > bd.height + 10) n.y = -10;
        n.flash = Math.max(0, n.flash - dt / 150);
      }
    }
    var t = 1;
    if (intro) {
      if (!intro.graph) intro.graph = signalRoutes();
      intro.elapsed += dt * 16.67;
      t = intro.elapsed / INTRO_MS;
      if (t >= 1) intro = null;
      else advanceSignal(t);
    }
    var visible = intro && nodes.map(function (n, index) {
      if (n.flash || index >= base) return 1;
      var route = intro.graph.routes[index];
      return fade((t - (route.reached ? route.at : 0.82)) / 0.14);
    });
    ctx.lineWidth = 1.2;
    for (i = 0; i < nodes.length; i++) {
      if (visible && !visible[i]) continue;
      n = nodes[i];
      for (j = i + 1; j < nodes.length; j++) {
        if (visible && !visible[j]) continue;
        m = nodes[j];
        var dx = n.x - m.x, dy = n.y - m.y;
        if (dx > LINK || dx < -LINK || dy > LINK || dy < -LINK) continue;
        var d = Math.sqrt(dx * dx + dy * dy);
        if (d >= LINK) continue;
        var glow = Math.max(n.flash, m.flash);
        var opacity = (1 - d / LINK) * (0.32 + glow * 0.6);
        ctx.strokeStyle = TPot.rgba(magenta, visible ? opacity * Math.min(visible[i], visible[j]) : opacity);
        ctx.beginPath();
        ctx.moveTo(n.x, n.y);
        ctx.lineTo(m.x, m.y);
        ctx.stroke();
      }
    }
    for (i = 0; i < nodes.length; i++) {
      if (visible && !visible[i]) continue;
      n = nodes[i];
      TPot.hexPath(ctx, n.x, n.y, n.r * (1 + n.flash * 1.4));
      ctx.fillStyle = n.flash > 0 ? TPot.rgba(n.fresh ? glass : magenta, 0.5 + n.flash * 0.5)
                                   : TPot.rgba(magenta, 0.5 * (visible ? visible[i] : 1));
      ctx.fill();
    }
    if (intro) signals(t, magenta, glass);
  }

  function loop(now) {
    var dt = Math.max(0, Math.min(3, (now - last) / 16.67));
    last = now;
    draw(dt);
    raf = requestAnimationFrame(loop);
  }

  TPot.effects.net = {
    start: function (e, animate) {
      env = e;
      bd = e.backdrop;
      still = e.reduced;
      pointer = null;
      populate();
      onResize = function () { populate(); if (still) draw(0); };
      onMove = function (ev) { pointer = { x: ev.clientX, y: ev.clientY }; };
      onLeave = function () { pointer = null; };
      window.addEventListener('resize', onResize);
      window.addEventListener('pointermove', onMove, { passive: true });
      document.addEventListener('pointerleave', onLeave);
      last = performance.now();
      if (animate) intro = { elapsed: 0, graph: null };
      if (still) draw(0); else raf = requestAnimationFrame(loop);
    },
    finishIntro: function () {
      if (!intro) return;
      intro = null;
      draw(0);
    },
    setReduced: function (reduce) {
      still = reduce;
      intro = null;
      cancelAnimationFrame(raf);
      last = performance.now();
      draw(0);
      raf = still ? 0 : requestAnimationFrame(loop);
    },
    attack: function (fresh) {
      if (!nodes || !nodes.length) return;
      var n = nodes[Math.floor(Math.random() * nodes.length)];
      n.flash = 1;
      n.fresh = !!fresh;
      if (!still) {
        // a new node comes in at an edge, the oldest added one leaves
        var side = Math.floor(Math.random() * 4), x = Math.random() * bd.width, y = Math.random() * bd.height;
        if (side === 0) x = -8; else if (side === 1) x = bd.width + 8; else if (side === 2) y = -8; else y = bd.height + 8;
        var add = node(x, y);
        add.added = true;
        add.flash = 0.6;
        nodes.push(add);
        if (nodes.length > base + EXTRA) {
          for (var i = base; i < nodes.length; i++) if (nodes[i].added) { nodes.splice(i, 1); break; }
        }
      } else {
        draw(0);
      }
    },
    rest: function () {},
    stop: function () {
      if (raf) cancelAnimationFrame(raf);
      raf = 0;
      window.removeEventListener('resize', onResize);
      window.removeEventListener('pointermove', onMove);
      document.removeEventListener('pointerleave', onLeave);
      if (bd) bd.clear();
      nodes = null;
      intro = null;
    }
  };
})();
