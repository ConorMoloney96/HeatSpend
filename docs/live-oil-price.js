// Live delivered oil price: the median price per litre of the freshest 1,000 L
// supplier listings that the daily scraper collects (supplier-prices.json).
// Pages call loadLiveOilPrice(); it resolves to null when no usable data loads,
// and callers then keep the SEAI benchmark from benchmarks.js.

const LIVE_OIL_SOURCES = [
  'supplier-prices.json',
  'https://raw.githubusercontent.com/ConorMoloney96/HeatSpend/main/docs/supplier-prices.json'
];
const LIVE_OIL_WINDOW_HOURS = 72;   // listings checked within 72 h of the newest check
const LIVE_OIL_MAX_AGE_DAYS = 7;    // ignore the whole snapshot if it is older than this
const LIVE_OIL_MIN_LISTINGS = 3;

async function fetchOilRows(url) {
  const response = await fetch(url, { signal: AbortSignal.timeout(6000) });
  if (!response.ok) throw new Error('Price data unavailable');
  const rows = await response.json();
  if (!Array.isArray(rows) || rows.length === 0) throw new Error('No prices available');
  return rows;
}

function median(values) {
  const sorted = [...values].sort((a, b) => a - b);
  const mid = Math.floor(sorted.length / 2);
  return sorted.length % 2 ? sorted[mid] : (sorted[mid - 1] + sorted[mid]) / 2;
}

function summariseOilRows(rows) {
  const listings = rows.filter(row =>
    row.litres === 1000 && Number.isFinite(row.total) && Date.parse(row.checked));
  if (!listings.length) return null;
  const newest = Math.max(...listings.map(row => Date.parse(row.checked)));
  if (Date.now() - newest > LIVE_OIL_MAX_AGE_DAYS * 864e5) return null;
  const fresh = listings.filter(row =>
    newest - Date.parse(row.checked) <= LIVE_OIL_WINDOW_HOURS * 36e5);
  const perLitre = fresh.map(row => row.total / row.litres)
    .filter(price => price >= 0.3 && price <= 5);
  if (perLitre.length < LIVE_OIL_MIN_LISTINGS) return null;
  return {
    price: Math.round(median(perLitre) * 100) / 100,
    listings: perLitre.length,
    suppliers: new Set(fresh.map(row => row.provider)).size,
    checked: new Date(newest)
  };
}

let liveOilPromise;
function loadLiveOilPrice() {
  liveOilPromise ??= Promise.allSettled(LIVE_OIL_SOURCES.map(fetchOilRows)).then(results => {
    let best = null;
    for (const result of results) {
      if (result.status !== 'fulfilled') continue;
      const summary = summariseOilRows(result.value);
      if (summary && (!best || summary.checked > best.checked)) best = summary;
    }
    return best;
  }).catch(() => null);
  return liveOilPromise;
}

function formatLiveOilDate(date) {
  return new Intl.DateTimeFormat('en-IE', {
    timeZone: 'Europe/Dublin', day: 'numeric', month: 'short', year: 'numeric'
  }).format(date);
}
