'use strict';
// Apply the saved palette before first paint, on the read-only dashboard.
try {
  document.documentElement.classList.toggle('light', localStorage.getItem('theme') === 'light');
} catch { /* Private browsing may block storage. */ }
