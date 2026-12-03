'use strict';

window.addEventListener('DOMContentLoaded', () => {
  const notice = document.getElementById('honey-notice');
  try {
    window.honeyScene = new TPot.HoneyScene({
      root: document.getElementById('cluster'),
      canvas: document.getElementById('honey-scene'),
      logo: document.querySelector('.logo'),
      reduced: matchMedia('(prefers-reduced-motion: reduce)').matches,
      onNotice(message) {
        notice.textContent = message || '';
      }
    });
  } catch (error) {
    window.honeyError = error.message;
    notice.textContent = error.message;
  }
});
