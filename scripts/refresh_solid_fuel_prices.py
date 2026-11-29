"""Fetch public solid-fuel listings (wood briquettes, kiln-dried logs, peat briquettes).

Reads only public catalogue data: Shopify's products.json, schema.org Product
markup on product pages, and a category page's product list. No forms are submitted.
"""
import html
import json
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urljoin
from urllib.request import Request, urlopen

OUTPUT = Path(__file__).resolve().parents[1] / "docs" / "solid-fuel-prices.json"

# SEAI Domestic Fuel Cost Comparison calorific values (kWh per kg).
KWH_PER_KG = {"wood-briquettes": 4.8, "kiln-dried-logs": 4.16}
# SEAI's last peat rows gave 67 kWh per bale of peat briquettes; a standard bale is 12.5 kg.
PEAT_BALE_KWH = 67.0
PEAT_BALE_KG = 12.5


def fetch(url):
    request = Request(url, headers={"User-Agent": "HeatSpend public price checker/1.0"})
    with urlopen(request, timeout=20) as response:
        return response.read().decode("utf-8", errors="replace")


def plain(text):
    text = re.sub(r"(?s)<(script|style).*?</\1>", " ", text or "")
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", text))).strip()


def fuel_type(title, description=""):
    """Classify a listing, or None if it isn't one of the three fuels (or is ambiguous)."""
    title = plain(title).lower()
    both = title + " " + plain(description).lower()
    if re.search(r"kindling|firelighter|charcoal|lignite|coal|ovoid|basket|holder|rack|horse|"
                 r"decoration|candle|led|tray|starter|bundle|offer\s*1", title):
        return None
    if re.search(r"peat\s*briquet", title):
        return "peat-briquettes"
    if re.search(r"briquet|heat\s*logs?|fire\s*logs?|eco\s*logs?", title):
        if re.search(r"peat|lignite|coal", both):
            return None
        if re.search(r"hardwood|softwood|\bwood\b|willow|sawdust|biomass", both):
            return "wood-briquettes"
        return None
    if re.search(r"kiln[\s-]*dried", title) and re.search(r"\blogs?\b|firewood|hardwood|beech|ash|birch|oak", title):
        return "kiln-dried-logs"
    return None


def pack_kg(title, description="", grams=0):
    """Weight of the whole listing in kg: "30 x 13kg", "450kg", "80 bales"; else Shopify grams."""
    title = plain(title)
    multi = re.search(r"(?i)(\d+)\s*[x×]\s*(\d+(?:\.\d+)?)\s*kg", title)
    if multi:
        return int(multi[1]) * float(multi[2])
    single = re.search(r"(?i)(\d+(?:\.\d+)?)\s*kg\b", title)
    if single:
        return float(single[1])
    bales = re.search(r"(?i)(\d+)\s*bales?\b", title)
    if bales and re.search(r"(?i)peat", title):
        return int(bales[1]) * PEAT_BALE_KG
    if grams and grams > 0:
        return grams / 1000
    described = re.search(r"(?i)(\d+(?:\.\d+)?)\s*kg\b", plain(description))
    return float(described[1]) if described else None


def listing(fuel, title, kg, price, source):
    if not fuel or not kg or not price or price <= 0:
        return None
    if fuel == "peat-briquettes":
        kwh = kg / PEAT_BALE_KG * PEAT_BALE_KWH
    else:
        kwh = kg * KWH_PER_KG[fuel]
    per_kg = price / kg
    if not 0.15 <= per_kg <= 4:  # Implausible: likely a misread weight or price.
        return None
    name = re.sub(r"\s*\|\s*[A-Z0-9-]{2,12}\s*$", "", plain(title))  # Drop shop codes like "| EB10".
    return dict(fuel=fuel, product=name, pack_kg=round(kg, 2), price=round(price, 2),
                kwh=round(kwh, 1), source=source)


def shopify(site):
    rows = []
    page = 1
    while True:
        products = json.loads(fetch(urljoin(site, f"/products.json?limit=250&page={page}")))["products"]
        for product in products:
            variant = product["variants"][0]
            if not variant.get("available", True):
                continue
            fuel = fuel_type(product["title"], product.get("body_html", ""))
            kg = pack_kg(product["title"], product.get("body_html", ""), variant.get("grams", 0))
            row = listing(fuel, product["title"], kg, float(variant["price"]),
                          urljoin(site, "/products/" + product["handle"]))
            if row:
                rows.append(row)
        if len(products) < 250:
            return rows
        page += 1


def schema_product(page):
    for block in re.findall(r'(?s)<script[^>]+application/ld\+json[^>]*>(.*?)</script>', page):
        try:
            stack = [json.loads(block.strip())]
        except ValueError:
            continue
        while stack:
            item = stack.pop()
            if isinstance(item, list):
                stack.extend(item)
            elif isinstance(item, dict):
                if item.get("@type") in ("Product", ["Product"]):
                    return item
                stack.extend(v for v in item.values() if isinstance(v, (dict, list)))
    return None


def offer_price(product):
    offers = product.get("offers")
    offers = offers[0] if isinstance(offers, list) else offers or {}
    if "OutOfStock" in str(offers.get("availability", "")):
        return None
    price = offers.get("price")
    if price is None:
        spec = offers.get("priceSpecification")
        spec = spec[0] if isinstance(spec, list) else spec or {}
        price = spec.get("price")
    return float(price) if price not in (None, "") else None


def product_pages(urls):
    rows = []
    for url in urls:
        page = fetch(url)
        product = schema_product(page)
        if not product:
            # Some shops intermittently serve a page variant without product markup.
            time.sleep(5)
            page = fetch(url)
            product = schema_product(page)
        if not product:
            continue
        title = product.get("name", "")
        description = product.get("description", "")
        if not re.search(r"(?i)\d\s*kg", plain(description)):
            # Fall back to the page's own "Weight: N kg" line, never to unrelated page text.
            weight = re.search(r"(?i)\bweight\b[^0-9]{0,20}(\d+(?:\.\d+)?)\s*kg", plain(page))
            description += f" {weight[1]} kg" if weight else ""
        row = listing(fuel_type(title, description), title, pack_kg(title, description),
                      offer_price(product), url)
        if row:
            rows.append(row)
    return rows


def woodies():
    """Woodie's heating-fuel category lists products; each product page carries schema.org markup."""
    category = fetch("https://www.woodies.ie/heating-fuels/shop-all-heating-fuels")
    titles = re.findall(r'class="ProductList-productListTitle[^"]*" href="(/[a-z0-9-]+)">([^<]+)</a>', category)
    urls = sorted({urljoin("https://www.woodies.ie/", href) for href, title in titles if fuel_type(title, "wood")})
    return product_pages(urls)


SELLERS = [
    ("Ganly's", "Nationwide delivery, or collect in Athlone", lambda: shopify("https://www.ganlys.ie/")),
    ("Woodie's", "Nationwide delivery, or collect in store", woodies),
    ("MCL Direct", "Free delivery around Newbridge; pallet charge elsewhere",
     lambda: product_pages(["https://mcldirect.com/product/pallet-of-80-bales-of-bord-na-mona-peat-briquettes/"])),
    ("TJ O'Mahony", "Delivery or collection from TJ O'Mahony branches",
     lambda: product_pages(["https://tjomahony.ie/best-sellers/kiln-dried-beech-firewood-log-crate-400kg-88beech400.html"])),
]


def main():
    previous = json.loads(OUTPUT.read_text()) if OUTPUT.exists() else []
    rows = []
    successes = 0
    for seller, area, fetch_listings in SELLERS:
        try:
            found = fetch_listings()
            if not found:
                raise ValueError("No in-stock listing with a readable weight and price")
            checked = datetime.now(timezone.utc).isoformat(timespec="seconds")
            rows.extend(dict(seller=seller, area=area, checked=checked, **row) for row in found)
            successes += 1
            print(f"{seller}: {[(r['fuel'], r['product'][:40], r['pack_kg'], r['price']) for r in found]}")
        except Exception as error:
            print(f"{seller}: {error}")
            rows.extend(row for row in previous if row["seller"] == seller)
    if not successes:
        raise SystemExit("No solid fuel prices refreshed")
    rows.sort(key=lambda row: (row["fuel"], row["price"] / row["kwh"]))
    OUTPUT.write_text(json.dumps(rows, indent=2) + "\n")


if __name__ == "__main__":
    main()
