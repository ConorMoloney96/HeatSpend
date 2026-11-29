const fuel = document.querySelector('#fuel-type');
const body = document.querySelector('#fuel-prices');
const status = document.querySelector('#fuel-status');
const euro = new Intl.NumberFormat('en-IE', { style: 'currency', currency: 'EUR' });
const kg = new Intl.NumberFormat('en-IE', { maximumFractionDigits: 1 });
const dateFormat = new Intl.DateTimeFormat('en-IE', {
  timeZone: 'Europe/Dublin', dateStyle: 'medium', timeStyle: 'short'
});
const latestData = 'https://raw.githubusercontent.com/ConorMoloney96/HeatSpend/main/docs/solid-fuel-prices.json';
let listings = [];

async function getListings(url) {
  const response = await fetch(url, { signal: AbortSignal.timeout(6000) });
  if (!response.ok) throw new Error('Price data unavailable');
  const rows = await response.json();
  if (!Array.isArray(rows) || rows.length === 0) throw new Error('No prices available');
  return rows;
}

function render() {
  const rows = listings
    .filter(row => row.fuel === fuel.value)
    .sort((a, b) => a.price / a.kwh - b.price / b.kwh);
  body.replaceChildren();
  for (const row of rows) {
    const tr = body.insertRow();
    const seller = document.createElement('a');
    seller.href = /^https:\/\//.test(row.source) ? row.source : '#';
    seller.textContent = row.seller;
    tr.insertCell().append(seller);
    tr.insertCell().textContent = row.product;
    tr.insertCell().textContent = kg.format(row.pack_kg) + ' kg';
    tr.insertCell().textContent = euro.format(row.price);
    tr.insertCell().textContent = '€' + (row.price / row.pack_kg).toFixed(2);
    tr.insertCell().textContent = (row.price / row.kwh * 100).toFixed(1) + 'c';
    tr.insertCell().textContent = row.area;
    const checked = new Date(row.checked);
    const older = Date.now() - checked.getTime() > 30 * 60 * 60 * 1000;
    tr.insertCell().textContent = dateFormat.format(checked) + (older ? ' · Older listing' : '');
  }
  status.textContent = rows.length
    ? 'Cheapest fuel cost per kWh first. Add delivery to compare totals for your address.'
    : 'No listings with a stated pack weight are available for this fuel right now.';
}

async function load() {
  const snapshots = await Promise.allSettled([getListings('solid-fuel-prices.json'), getListings(latestData)]);
  let newest = 0;
  for (const snapshot of snapshots) {
    if (snapshot.status !== 'fulfilled') continue;
    const checked = Math.max(...snapshot.value.map(row => Date.parse(row.checked)));
    if (checked > newest) {
      newest = checked;
      listings = snapshot.value;
    }
  }
  if (!listings.length) {
    status.textContent = 'Prices could not load. Try again later.';
    return;
  }
  render();
}

fuel.addEventListener('change', render);
load();
