// A component with a timer, a document listener and a cleanup, for inplace.test.mjs.
window.e2eInplace = window.e2eInplace || { loads: 0, started: 0, stopped: 0, ticks: 0, pings: 0 };
window.e2eInplace.loads += 1;
window.DluxDom.component('[data-e2e-ticker]', (element, scope) => {
  const seen = window.e2eInplace;
  seen.started += 1;
  scope.every(20, () => { seen.ticks += 1; element.textContent = String(seen.ticks); });
  document.addEventListener('e2e:ping', () => { seen.pings += 1; }, { signal: scope.signal });
  // As a poll does whose answer comes late.
  return () => { seen.stopped += 1; scope.every(20, () => { seen.ticks += 1; }); };
});
