// Comb: a honeycomb over the whole window. Every attack lights a cell that fades out again, attacks
// from new sources light brighter. On load the comb assembles from the logo outwards.
(function () {
  'use strict';
  var TPot = window.TPot = window.TPot || {};
  TPot.effects = TPot.effects || {};

  var LIFE = 2600;          // ms a lit cell takes to fade
  var LIFE_FRESH = 3800;

  var env, bd, grid, lit, raf, resting, still, onResize;

  // a cell that is not under the text of the page, if one is found in a few tries
  function pick() {
    var avoid = env.avoid(), best = null, cells = grid.cells, R = grid.radius;
    for (var t = 0; t < 6; t++) {
      var c = cells[Math.floor(Math.random() * cells.length)], free = true;
      for (var k = 0; k < avoid.length; k++) {
        var a = avoid[k];
        if (c.x > a.left - R && c.x < a.right + R && c.y > a.top - R && c.y < a.bottom + R) { free = false; break; }
      }
      best = c;
      if (free) break;
    }
    return best;
  }

  function draw(now) {
    var ctx = bd.ctx;
    var assembling = grid.draw(now);
    var magenta = TPot.color('magenta'), glass = TPot.color('glass');
    for (var j = lit.length - 1; j >= 0; j--) {
      var l = lit[j], life = l.fresh ? LIFE_FRESH : LIFE;
      var k = still ? 1 : 1 - (now - l.t) / life;
      if (k <= 0) { lit.splice(j, 1); continue; }
      var a = k * k * (l.fresh ? 0.95 : 0.7) * l.strength;
      TPot.hexPath(ctx, l.c.x, l.c.y, grid.radius * 0.9);
      ctx.fillStyle = TPot.rgba(magenta, a);
      ctx.fill();
      ctx.strokeStyle = l.fresh ? TPot.rgba(glass, a * 0.7) : TPot.rgba(magenta, Math.min(1, a * 1.6));
      ctx.lineWidth = l.fresh ? 1.5 : 1;
      ctx.stroke();
    }
    if (resting) {
      ctx.fillStyle = 'rgba(0,0,0,0.45)';
      ctx.fillRect(0, 0, bd.width, bd.height);
    }
    return assembling;
  }

  function loop(now) {
    var assembling = draw(now);
    raf = (assembling || lit.length) && !still ? requestAnimationFrame(loop) : 0;
  }

  function wake() {
    if (!raf && !still) raf = requestAnimationFrame(loop);
    if (still) draw(performance.now());
  }

  TPot.effects.comb = {
    start: function (e, intro) {
      env = e;
      bd = e.backdrop;
      lit = [];
      resting = false;
      still = e.reduced;
      grid = new TPot.CombBackdrop(e, intro);
      onResize = function () { grid.resize(); wake(); };
      window.addEventListener('resize', onResize);
      wake();
    },
    finishIntro: function () { if (grid.finish()) draw(performance.now()); },
    attack: function (fresh, strength) {
      if (!grid) return;
      if (still && lit.length > 90) lit.shift();
      lit.push({ c: pick(), t: performance.now(), fresh: !!fresh, strength: strength || 1 });
      wake();
    },
    // reduced motion: a still picture of the last minute instead of fading cells
    minute: function () {
      if (still) lit = [];
    },
    rest: function (on) {
      resting = !!on;
      wake();
      if (!raf) draw(performance.now());
    },
    stop: function () {
      if (raf) cancelAnimationFrame(raf);
      raf = 0;
      window.removeEventListener('resize', onResize);
      if (bd) bd.clear();
      grid = null;
      lit = [];
    }
  };
})();
