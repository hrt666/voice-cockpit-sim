'use strict';

// The fragment identifies the current run, suite or pair. Keep it when skipping the header.
document.querySelector('.skip').addEventListener('click', event => {
  event.preventDefault();
  document.getElementById('main').focus();
});
