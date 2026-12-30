// The lists of e2e/sortable.html that a script starts, and a note of every report.
window.e2eReports = [];
window.e2eClicks = 0;
const note = (list) => ({ key, from, to, fromIndex, index, order, fromOrder, source }) => window.e2eReports.push(
  { list, key, from: from.id, to: to.id, fromIndex, index, order: order.join(), fromOrder: fromOrder.join(), source });

document.addEventListener('dlux:sorted', (event) => note('event')(event.detail));
document.getElementById('strip').addEventListener('click', () => { window.e2eClicks += 1; });
document.getElementById('opener').addEventListener('click', (event) => event.target.setAttribute('aria-expanded', 'true'));

DluxDom.ready(() => DluxAssets.load('sortable').then(() => {
  const el = (id) => document.getElementById(id);
  DluxSortable.create(el('strip'), { items: '.pill', key: 'data-id', axis: 'x', onChange: note('strip') });
  const canDrop = ({ key, to }) => key !== 'Locked' || to.id === 'left';
  const label = (item) => item.querySelector('span').textContent;
  const shared = { group: 'colours', handle: '.grip', canDrop, labels: { item: label }, onChange: note('pair') };
  DluxSortable.create(el('left'), shared);
  DluxSortable.create(el('right'), shared);
  DluxSortable.create(el('grid'), { handle: '.grip', axis: 'grid', onChange: note('grid') });
  DluxSortable.create(el('scroll'), { onChange: note('scroll') });

  // A caller that keeps the data and draws the whole list anew after every change.
  window.e2eData = ['x', 'y', 'z'];
  window.e2eDraw = () => {
    el('drawn').innerHTML = window.e2eData.map((key) => `<li data-dlux-sortable-item="${key}"><button type="button" class="grip" aria-label="Move ${key}">::</button> ${key}</li>`).join('');
  };
  window.e2eDraw();
  DluxSortable.create(el('drawn'), {
    handle: '.grip',
    onChange: (change) => { note('drawn')(change); window.e2eData = change.order; window.e2eDraw(); },
  });
  document.documentElement.dataset.e2eSortable = 'ready';
}));
