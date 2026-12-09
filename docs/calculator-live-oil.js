// Replace the SEAI oil benchmark with the live supplier median once it loads.
// Runs after app.js, so it can use benchmarks, defaults, savedSettings, state,
// benchmarkControl() and render(). Visitors who already saved their own settings
// keep their oil price; "Apply benchmark" then gives them the live median.
loadLiveOilPrice().then(live => {
  if (!live) return;
  benchmarks.oil = [
    live.price,
    `€${live.price.toFixed(2)}/L · median of ${live.listings} supplier listings for 1,000 L`,
    `HeatSpend supplier prices · ${formatLiveOilDate(live.checked)}`,
    'heating-oil.html'
  ];
  defaults.oil = live.price;

  const control = document.querySelector('[data-benchmark="oil"]')?.closest('.benchmark');
  if (control) control.outerHTML = benchmarkControl('oil');

  if (!('oil' in savedSettings)) {
    state.oil = live.price;
    const input = document.querySelector('#f-oil');
    if (input && document.activeElement !== input) input.value = live.price;
    render();
  }

  const notice = document.querySelector('.notice');
  if (notice) {
    notice.textContent = 'ⓘ Oil starts from the median of current supplier listings; other fuels start ' +
      'from dated national benchmarks. Enter your own quotes and tariffs for a closer estimate. ' +
      'Your delivered price may differ.';
  }
});
