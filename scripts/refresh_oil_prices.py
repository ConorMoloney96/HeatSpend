"""Fetch public supplier listings without submitting quote or order forms."""
import json
import re
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from urllib.request import Request, urlopen

OUTPUT = Path(__file__).resolve().parents[1] / "docs" / "supplier-prices.json"
VOLUMES = (300, 500, 1000)


class ProductTags(HTMLParser):
    def __init__(self):
        super().__init__()
        self.products = []

    def handle_starttag(self, tag, attrs):
        product = dict(attrs).get("data-wnd_product_item_data")
        if tag == "a" and product:
            self.products.append(json.loads(product))


def parse_prices(provider, html):
    if provider == "Dublin Oil":
        matches = re.findall(r'<option\s+value="([\d.]+)"\s+data-name="Kerosene (\d+)\s*L"', html)
        return {int(litres): float(price) for price, litres in matches}
    if provider == "Duffy Oils":
        matches = re.findall(
            r'<div id="qty">(\d+)L</div><div id="ftype">HOME HEATING OIL</div>'
            r'<div id="prcwrap"><div id="prc"><sup>&euro;</sup>([\d,]+)<sup>(\.\d\d)</sup>',
            html,
        )
        return {int(litres): float(euros.replace(",", "") + cents) for litres, euros, cents in matches}

    if provider in {"Bective Oil", "Coyle Fuels"}:
        price_markup = (
            r'<span class="woocommerce-Price-amount amount"><bdi>'
            r'<span class="woocommerce-Price-currencySymbol"[^>]*>&euro;</span>'
            r'([\d,]+\.\d{2})</bdi>'
        )
        if provider == "Bective Oil":
            pattern = r'<h2\b[^>]*>(\d+) Litres</h2>\s*<div data-block-name="woocommerce/product-price"[^>]*>\s*<div[^>]*>\s*'
        else:
            pattern = r'<div>(\d+)</div>\s*<div><span class="price">'
        matches = re.findall(pattern + price_markup, html)
        return {int(litres): float(price.replace(",", "")) for litres, price in matches}
    if provider == "Cosyhome Fuels":
        matches = re.findall(
            r'<div id="qty[a-z]+">(\d+)L<span id="qty_title">Home<br\s*/?>Heating Oil</span></div>'
            r'<div id="prc"><span class="superscript">&euro;</span>([\d,]+)'
            r'<span class="superscript">(\.\d{2})</span>',
            html,
        )
        return {int(litres): float(euros.replace(",", "") + cents) for litres, euros, cents in matches}

    parser = ProductTags()
    parser.feed(html)
    prices = {}
    for product in parser.products:
        quantity = re.fullmatch(r"(\d+)\s+Litres", product.get("name", ""), re.I)
        if quantity and product.get("category") == "Kerosene Pricing":
            prices[int(quantity[1])] = float(product["price"])
    return prices


def fetch(url):
    request = Request(url, headers={"User-Agent": "HeatSpend public price checker/1.0"})
    with urlopen(request, timeout=20) as response:
        return response.read().decode("utf-8", errors="replace")


def store_api(site, path):
    """Read WooCommerce's public Store API, the same catalogue data a shop page shows."""
    return json.loads(fetch(site.rstrip("/") + "/wp-json/wc/store/v1/" + path))


def litres_in(text):
    match = re.fullmatch(r"\s*(\d[\d,]*)\s*(?:L|lts?|ltrs?|litres?|liters?)\.?\s*", text, re.I)
    return int(match[1].replace(",", "")) if match else None


def store_price(product):
    prices = product["prices"]
    return int(prices["price"]) / 10 ** prices["currency_minor_unit"]


def buyable(product):
    return product.get("is_purchasable", True) and product.get("is_in_stock", True)


def category_area(category):
    """Name the towns a county category lists, e.g. "Delivering to Carrick-on-Suir"."""
    text = re.sub(r"<[^>]+>|\s+", " ", category.get("description", "")).strip()
    towns = re.fullmatch(r"(?i)delivering to (.+?)\.?", text)
    if not towns:
        return f"County {category['name']}"
    towns = [town.strip() for town in towns[1].split(",") if town.strip()]
    if len(towns) > 3:
        return f"Parts of County {category['name']}"
    named = towns[0] if len(towns) == 1 else ", ".join(towns[:-1]) + " and " + towns[-1]
    return f"{named}, Co. {category['name']}"


def county_listings(site):
    """Simple products named "<n> Litres", one set per county category (Mr Oil)."""
    areas = {category["id"]: category_area(category)
             for category in store_api(site, "products/categories?per_page=100")}
    listings = {}
    page = 1
    while True:
        products = store_api(site, f"products?per_page=100&page={page}")
        for product in products:
            litres = litres_in(product["name"])
            if litres not in VOLUMES or not buyable(product):
                continue
            for category in product.get("categories", []):
                key = (areas.get(category["id"], f"County {category['name']}"), category.get("link") or site, litres)
                listings[key] = min(store_price(product), listings.get(key, float("inf")))
        if len(products) < 100:
            return listings
        page += 1


def page_listings(provider, area, source):
    prices = parse_prices(provider, fetch(source))
    return {(area, source, litres): total for litres, total in prices.items() if litres in VOLUMES}


PROVIDERS = [
    ("Bective Oil", lambda: page_listings("Bective Oil", "Selected towns in Meath", "https://bectiveoil.ie/")),
    ("Coyle Fuels", lambda: page_listings("Coyle Fuels", "Inishowen and Donegal", "https://coylefuels.com/")),
    ("Cosyhome Fuels", lambda: page_listings("Cosyhome Fuels", "County Donegal", "https://cosyhomefuels.com/")),
    ("Dublin Oil", lambda: page_listings("Dublin Oil", "County Dublin", "https://dublinoil.ie/")),
    ("Duffy Oils", lambda: page_listings("Duffy Oils", "Parts of Louth, Cavan and Monaghan", "https://duffyoils.ie/")),
    ("KFS Oils", lambda: page_listings("KFS Oils", "County Wexford", "https://www.kfsoils.ie/all-products/")),
    ("Mr Oil", lambda: county_listings("https://www.mroil.ie/")),
]


def main():
    previous = json.loads(OUTPUT.read_text()) if OUTPUT.exists() else []
    rows = []
    successes = 0
    for provider, listings in PROVIDERS:
        try:
            found = {key: total for key, total in listings().items() if 0.3 <= total / key[2] <= 5}
            if not found:
                raise ValueError("No supported order size had a plausible price")
            checked = datetime.now(timezone.utc).isoformat(timespec="seconds")
            rows.extend(dict(provider=provider, area=area, source=source, litres=litres,
                             total=total, checked=checked)
                        for (area, source, litres), total in sorted(found.items()))
            successes += 1
            print(f"{provider}: {sorted((area, litres, total) for (area, _, litres), total in found.items())}")
        except Exception as error:
            print(f"{provider}: {error}")
            rows.extend(row for row in previous if row["provider"] == provider)
    if not successes:
        raise SystemExit("No supplier prices refreshed")
    OUTPUT.write_text(json.dumps(rows, indent=2) + "\n")


if __name__ == "__main__":
    main()
