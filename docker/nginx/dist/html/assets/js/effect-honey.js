// The backdrop belongs to the effect; the tool cells share the scene in every mode.
(function () {
  'use strict';
  var TPot = window.TPot;
  var env, grid, raf;

  function frame(now) {
    raf = grid.draw(now) ? requestAnimationFrame(frame) : 0;
  }

  function resize() {
    grid.resize();
    if (!raf) frame(performance.now());
  }

  TPot.effects.honey = {
    start: function (e, intro) {
      env = e;
      grid = new TPot.CombBackdrop(e, intro);
      frame(performance.now());
      window.addEventListener('resize', resize);
      env.honeyScene.setHoney(true);
    },
    finishIntro: function () {
      if (!grid.finish()) return;
      cancelAnimationFrame(raf);
      frame(performance.now());
    },
    data: function (d) { env.honeyScene.data(d.activity); },
    attack: function (fresh, strength) { env.honeyScene.attack(fresh, strength); },
    rest: function (on) { env.honeyScene.rest(on); },
    stop: function () {
      cancelAnimationFrame(raf);
      raf = 0;
      grid = null;
      window.removeEventListener('resize', resize);
      env.backdrop.clear();
      env.honeyScene.setHoney(false);
    }
  };
})();
