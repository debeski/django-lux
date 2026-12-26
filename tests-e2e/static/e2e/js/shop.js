// A project's page script as docs/developer-guide.md describes it.
window.DluxDom.component('[data-e2e-counter]', (counter, scope) => {
  window.e2eRunning = (window.e2eRunning || 0) + 1;
  scope.every(50, () => { counter.textContent = Number(counter.textContent) + 1; });
  document.addEventListener('dlux:page-leave', (event) => {
    if (document.querySelector('[data-e2e-note]').value) event.preventDefault();
  }, { signal: scope.signal });
  return () => { window.e2eRunning -= 1; };
});
