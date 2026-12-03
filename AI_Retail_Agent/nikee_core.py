"""
NIKEE core: product catalogue, search, cart / wishlist / checkout rules, agent tools and the AI shopping agent.
Shared by the notebook (for testing) and the Streamlit website (app.py).

Nothing in this module needs Streamlit, so every rule can be unit-tested on its own.
"""

import os
import re
import json
import secrets
import urllib.parse
from datetime import datetime
from functools import lru_cache
from pathlib import Path

import pandas as pd

BRAND = "NIKEE"
MODEL = os.environ.get("NIKEE_MODEL", "openai/gpt-oss-20b")

BASE_DIR = Path(__file__).resolve().parent
ASSET_DIR = Path(os.environ.get("NIKEE_ASSET_DIR", BASE_DIR / "nikee_assets"))   # optimised shoe photos live here

# ----------------------------------------------------------------------------- store settings
FREE_SHIPPING_THRESHOLD = 5000      # orders at or above this are shipped free (matches the promo bar)
SHIPPING_FEE = 199                  # flat shipping charge below the threshold (rupees)
GST_RATE = 0.18                     # footwear GST used for the tax line
PRICES_INCLUDE_TAX = True           # True: prices already include GST (shown as "included"); False: GST is added at checkout
SALE_MIN_DISCOUNT = 10.0            # a product counts as "Sale" from this discount (%) upwards

# =============================================================================
# PRODUCT CATALOGUE
# NK001-NK010: your original 10 products (unchanged).
# NK011-NK020: the 10 women's models from the Nike women's catalogue PDF (prices = PDF indicative prices, not live prices).
# Ratings, review counts, sizes and stock are SAMPLE (demo) data; NK011-NK020 prices are the PDF's indicative prices. Style codes / names / MRPs that were
# checked against nike.com are noted in the README.
# `image`  = direct photo link.  `page` = official nike.com product page (the image pipeline reads its og:image).
# Use global nike.com/t/... pages: nike.com/in/... redirects to nike.in, whose og:image is a generic banner (rejected).
# NK001-NK010 and NK011-NK020: every `image` link below is the "View shoe photo" link printed in your two PDFs, so no PDF has to be uploaded.
# Photo order: downloaded copy in nikee_assets/ -> the link itself loaded by the visitor's browser -> branded placeholder (never a broken icon).
# `color_hint` = colour used for search/filters until the photo's colour is detected.
# =============================================================================

_NIKE_PDP = ("https://static.nike.com/a/images/t_PDP_1728_v1/f_auto,q_auto:eco,"
             "u_9ddf04c7-2a9a-4d76-add1-d15af8f0263d,c_scale,fl_relative,w_1.0,h_1.0,fl_layer_apply/")

PRODUCTS = [
    {
        "product_id": "NK001", "name": "Nike Air Force 1 '07", "category": "Lifestyle", "gender": "Unisex",
        "price": 8995, "old_price": 9995, "rating": 4.8, "reviews": 1240, "sizes": "6,7,8,9,10,11,12", "stock": 25,
        "description": "Classic everyday sneaker; especially popular in white.",
        "features": "Classic silhouette, everyday comfort, versatile styling",
        "use_case": "Everyday casual wear and streetwear",
        "image": "https://images.moresneakers.com/nike-air-force-1-01-triple-white-iv4501-100-17830287205531.jpg",
        "page": "https://www.nike.com/t/air-force-1-07-mens-shoes-jBrhbr",      # CW2288-111, the classic white AF1
    },
    {
        "product_id": "NK002", "name": "Nike Dunk Low", "category": "Lifestyle", "gender": "Unisex",
        "price": 9495, "old_price": 10995, "rating": 4.7, "reviews": 986, "sizes": "6,7,8,9,10,11", "stock": 14,
        "description": "Basketball-inspired low-top with lots of colourways.",
        "features": "Basketball-inspired low-top, many colourways, street style",
        "use_case": "Casual and street style wear",
        "image": "https://imgnike-a.akamaihd.net/1300x1300/08159958A3.jpg",
    },
    {
        "product_id": "NK003", "name": "Nike Air Max 90", "category": "Lifestyle", "gender": "Men",
        "price": 11995, "old_price": 13495, "rating": 4.7, "reviews": 742, "sizes": "7,8,9,10,11,12", "stock": 11,
        "description": "Retro runner with visible Air cushioning.",
        "features": "Visible Air cushioning, retro runner style",
        "use_case": "Casual wear with retro running style",
        "image": "https://www.nike.com.kw/dw/image/v2/BDVB_PRD/on/demandware.static/-/Sites-akeneo-master-catalog/default/dw4c5f1929/nk/0fb/3/3/e/a/0/0fb33ea0_dd39_4349_9ed2_1bcc349b4c22.jpg",
    },
    {
        "product_id": "NK004", "name": "Nike Air Max Plus", "category": "Lifestyle", "gender": "Men",
        "price": 14995, "old_price": 16495, "rating": 4.6, "reviews": 518, "sizes": "8,9,10,11,12", "stock": 7,
        "description": "Bold wavy overlays and visible Air cushioning.",
        "features": "Wavy overlays, visible Air cushioning, bold design",
        "use_case": "Statement casual wear",
        "image": "https://static.nike.com/a/images/t_web_pw_592_v2/f_auto/72406781-d98a-492e-abda-3fab43ffb1f0/NIKE%2BAIR%2BMAX%2BPLUS%2BOG.png",
    },
    {
        "product_id": "NK005", "name": "Nike P-6000", "category": "Running", "gender": "Unisex",
        "price": 8495, "old_price": 9495, "rating": 4.4, "reviews": 336, "sizes": "6,7,8,9,10,11", "stock": 18,
        "description": "Y2K-inspired retro running style.",
        "features": "Retro running style, Y2K-inspired design",
        "use_case": "Retro running look for daily wear",
        "image": "https://static.nike.com/a/images/t_PDP_1728_v1/f_auto%2Cq_auto%3Aeco%2Cc_scale%2Cw_300%2Cu_9ddf04c7-2a9a-4d76-add1-d15af8f0263d%2Cc_scale%2Cfl_relative%2Cw_1.0%2Ch_1.0%2Cfl_layer_apply/912f0546-91c9-4901-bb3f-a74b6a6846a2/NIKE%2BP-6000.png",
    },
    {
        "product_id": "NK006", "name": "Nike Zoom Vomero 5", "category": "Running", "gender": "Women",
        "price": 13995, "old_price": 15495, "rating": 4.7, "reviews": 427, "sizes": "5,6,7,8,9", "stock": 9,
        "description": "Mesh-and-overlay runner often worn as a lifestyle sneaker.",
        "features": "Mesh and overlay upper, runner heritage, lifestyle styling",
        "use_case": "Running-inspired everyday wear",
        "image": "https://static.nike.com/a/images/t_web_pw_592_v2/f_auto/u_9ddf04c7-2a9a-4d76-add1-d15af8f0263d%2Cc_scale%2Cfl_relative%2Cw_1.0%2Ch_1.0%2Cfl_layer_apply/b7e1bbab-a65a-434c-81f7-6d3e5167c16e/NIKE%2BZOOM%2BVOMERO%2B5.png",
    },
    {
        "product_id": "NK007", "name": "Nike Pegasus Premium", "category": "Running", "gender": "Men",
        "price": 17995, "old_price": 19995, "rating": 4.8, "reviews": 295, "sizes": "7,8,9,10,11,12", "stock": 6,
        "description": "Performance road-running shoe with high cushioning.",
        "features": "High cushioning, performance road running",
        "use_case": "Road running and daily training",
        "image": "https://static.nike.com/a/images/t_PDP_1728_v1/f_auto%2Cq_auto%3Aeco%2Cc_scale%2Cw_300%2Cu_9ddf04c7-2a9a-4d76-add1-d15af8f0263d%2Cc_scale%2Cfl_relative%2Cw_1.0%2Ch_1.0%2Cfl_layer_apply/f7aed889-2f13-428b-9cb5-228e769818fe/NIKE%2BPEGASUS%2BPREMIUM.png",
    },
    {
        "product_id": "NK008", "name": "Air Jordan 1", "category": "Basketball", "gender": "Men",
        "price": 16995, "old_price": 18495, "rating": 4.9, "reviews": 1530, "sizes": "7,8,9,10,11,12", "stock": 5,
        "description": "Iconic basketball silhouette popular in streetwear.",
        "features": "Iconic basketball silhouette, streetwear favourite",
        "use_case": "Basketball heritage and streetwear",
        "image": "https://pushas.com/cdn/shop/files/Air-Jordan-1-Retro-High-OG-Chicago-Lost-and-Found-2022-1_1066x.jpeg?v=1745814847",
    },
    {
        "product_id": "NK009", "name": "Nike Cortez", "category": "Lifestyle", "gender": "Women",
        "price": 7995, "old_price": 8995, "rating": 4.3, "reviews": 264, "sizes": "5,6,7,8,9", "stock": 16,
        "description": "Lightweight retro classic with a slim profile.",
        "features": "Lightweight, slim profile, retro classic",
        "use_case": "Casual and retro-style everyday wear",
        "image": "https://nikeclprod.vtexassets.com/arquivos/ids/1136051/DM4044_108_A_PREM.jpg?v=638653057522400000",
    },
    {
        "product_id": "NK010", "name": "Nike Blazer Mid '77", "category": "Basketball", "gender": "Unisex",
        "price": 9995, "old_price": 10995, "rating": 4.5, "reviews": 389, "sizes": "6,7,8,9,10,11", "stock": 13,
        "description": "Vintage basketball-inspired mid-top sneaker.",
        "features": "Vintage mid-top, basketball-inspired design",
        "use_case": "Vintage street style",
        "image": "https://www.nike.sa/dw/image/v2/BDVB_PRD/on/demandware.static/-/Sites-akeneo-master-catalog/default/dw7c55783a/nk/7f1/3/a/7/5/e/7f13a75e_7227_4859_a6a8_adf116f5af2b.jpg?sh=2000&sm=fit&sw=2000",
    },

    # ------------------------------------------------------------------ women's collection (from the Nike women's catalogue PDF)
    {
        "product_id": "NK011", "name": "Nike Air Force 1 '07", "category": "Lifestyle", "gender": "Women",
        "price": 8195, "old_price": 8195, "rating": 4.5, "reviews": 100, "sizes": "4,5,6,7,8,9", "stock": 10,
        "description": "Classic everyday sneaker with a clean leather look and iconic basketball-inspired design.",
        "features": "Clean leather look, iconic basketball-inspired design",
        "use_case": "Everyday casual wear",
        "is_new": True, "demo_data": True,   # rating / reviews / sizes / stock are DEMO values; price = catalogue PDF indicative price
        "image": "https://www.nike.sa/dw/image/v2/BDVB_PRD/on/demandware.static/-/Sites-akeneo-master-catalog/default/dwf9a12c1a/nk/e77/7/c/8/8/1/e777c881_5b62_4250_92a6_362967f54cca.jpg?sh=2000&sm=fit&sw=2000",                          # link from the women's catalogue PDF
        "page": "https://www.nike.in/nike-air-force-1-07-women-s-shoes/p/24948378",
    },
    {
        "product_id": "NK012", "name": "Nike Dunk Low", "category": "Lifestyle", "gender": "Women",
        "price": 8295, "old_price": 8295, "rating": 4.5, "reviews": 100, "sizes": "4,5,6,7,8,9", "stock": 10,
        "description": "Basketball heritage meets everyday street style; available in a wide range of colourways.",
        "features": "Basketball heritage, street style, wide range of colourways",
        "use_case": "Street style and everyday wear",
        "is_new": True, "demo_data": True,   # rating / reviews / sizes / stock are DEMO values; price = catalogue PDF indicative price
        "image": "https://www.nike.sa/dw/image/v2/BDVB_PRD/on/demandware.static/-/Sites-akeneo-master-catalog/default/dwb6602ac5/nk/e74/9/4/e/1/f/e7494e1f_2f02_4b47_a016_5097e1b81989.png",                          # link from the women's catalogue PDF
        "page": "",
    },
    {
        "product_id": "NK013", "name": "Nike Air Max 90", "category": "Lifestyle", "gender": "Women",
        "price": 11895, "old_price": 11895, "rating": 4.5, "reviews": 100, "sizes": "4,5,6,7,8,9", "stock": 10,
        "description": "Retro running-inspired silhouette with visible Air cushioning and layered detailing.",
        "features": "Retro running-inspired silhouette, visible Air cushioning, layered detailing",
        "use_case": "Casual wear with retro style",
        "is_new": True, "demo_data": True,   # rating / reviews / sizes / stock are DEMO values; price = catalogue PDF indicative price
        "image": "https://www.buzzsneakers.rs/files/thumbs/files/images/slike-proizvoda/media/DH8/DH8010-600/images/thumbs_900/DH8010-600_900_900px.jpg",                          # link from the women's catalogue PDF
        "page": "",
    },
    {
        "product_id": "NK014", "name": "Nike Air Max Muse", "category": "Lifestyle", "gender": "Women",
        "price": 13995, "old_price": 13995, "rating": 4.5, "reviews": 100, "sizes": "4,5,6,7,8,9", "stock": 10,
        "description": "A bold modern lifestyle sneaker with sculpted lines and a distinctive Air Max profile.",
        "features": "Sculpted lines, distinctive Air Max profile, modern lifestyle design",
        "use_case": "Bold everyday lifestyle wear",
        "is_new": True, "demo_data": True,   # rating / reviews / sizes / stock are DEMO values; price = catalogue PDF indicative price
        "image": "https://www.nike.ae/dw/image/v2/BDVB_PRD/on/demandware.static/-/Sites-akeneo-master-catalog/default/dw6cf7ae61/nk/752/8/6/a/7/8/75286a78_9490_4d06_8d77_df25497bb55c.jpg?sh=2000&sm=fit&sw=2000",                          # link from the women's catalogue PDF
        "page": "",
    },
    {
        "product_id": "NK015", "name": "Nike P-6000", "category": "Lifestyle", "gender": "Women",
        "price": 7995, "old_price": 7995, "rating": 4.5, "reviews": 100, "sizes": "4,5,6,7,8,9", "stock": 10,
        "description": "Y2K-inspired retro runner with breathable mesh and layered overlays.",
        "features": "Y2K-inspired retro runner, breathable mesh, layered overlays",
        "use_case": "Retro everyday wear",
        "is_new": True, "demo_data": True,   # rating / reviews / sizes / stock are DEMO values; price = catalogue PDF indicative price
        "image": "https://www.nike.com.kw/dw/image/v2/BDVB_PRD/on/demandware.static/-/Sites-akeneo-master-catalog/default/dw719ac92d/nk/7dd/9/9/d/6/5/7dd99d65_ac80_47da_9668_f2696ce66c87.jpg",                          # link from the women's catalogue PDF
        "page": "https://www.nike.in/nike-p-6000-women-s-shoes/p/29403306",
    },
    {
        "product_id": "NK016", "name": "Nike Zoom Vomero 5", "category": "Lifestyle", "gender": "Women",
        "price": 14995, "old_price": 14995, "rating": 4.5, "reviews": 100, "sizes": "4,5,6,7,8,9", "stock": 10,
        "description": "Mesh-and-overlay runner with a layered early-2000s look and Zoom Air cushioning.",
        "features": "Mesh-and-overlay upper, layered early-2000s look, Zoom Air cushioning",
        "use_case": "Everyday wear with a retro running look",
        "is_new": True, "demo_data": True,   # rating / reviews / sizes / stock are DEMO values; price = catalogue PDF indicative price
        "image": "https://static.nike.com/a/images/t_PDP_1728_v1/f_auto%2Cq_auto%3Aeco%2Cc_scale%2Cw_300%2Cu_9ddf04c7-2a9a-4d76-add1-d15af8f0263d%2Cc_scale%2Cfl_relative%2Cw_1.0%2Ch_1.0%2Cfl_layer_apply/be87932a-2775-4089-b8ac-d78622deefc6/W%2BNIKE%2BZOOM%2BVOMERO%2B5.png",                          # link from the women's catalogue PDF
        "page": "",
    },
    {
        "product_id": "NK017", "name": "Nike Pegasus 42", "category": "Running", "gender": "Women",
        "price": 12995, "old_price": 12995, "rating": 4.5, "reviews": 100, "sizes": "4,5,6,7,8,9", "stock": 10,
        "description": "Road-running shoe designed for responsive cushioning during everyday runs.",
        "features": "Responsive cushioning, road-running design",
        "use_case": "Road running and everyday runs",
        "is_new": True, "demo_data": True,   # rating / reviews / sizes / stock are DEMO values; price = catalogue PDF indicative price
        "image": "https://adn-static1.nykaa.com/nykdesignstudio-images/pub/media/catalog/product/a/d/ad22b92Nike-IB1881-600_5.jpg?rnd=20200526195200&tr=w-1536",                          # link from the women's catalogue PDF
        "page": "",
    },
    {
        "product_id": "NK018", "name": "Air Jordan 1 Low SE", "category": "Lifestyle", "gender": "Women",
        "price": 11495, "old_price": 11495, "rating": 4.5, "reviews": 100, "sizes": "4,5,6,7,8,9", "stock": 10,
        "description": "An iconic basketball-inspired low-top that brings classic Jordan style to casual outfits.",
        "features": "Basketball-inspired low-top, classic Jordan style",
        "use_case": "Casual outfits and street style",
        "is_new": True, "demo_data": True,   # rating / reviews / sizes / stock are DEMO values; price = catalogue PDF indicative price
        "image": "https://www.nike.sa/dw/image/v2/BDVB_PRD/on/demandware.static/-/Sites-akeneo-master-catalog/default/dw4a70106d/nk/a0f/6/2/b/e/f/a0f62bef_d6c5_4325_b916_ace51b228129.jpg",                          # link from the women's catalogue PDF
        "page": "",
    },
    {
        "product_id": "NK019", "name": "Nike Vomero 18", "category": "Running", "gender": "Women",
        "price": 13295, "old_price": 13295, "rating": 4.5, "reviews": 100, "sizes": "4,5,6,7,8,9", "stock": 10,
        "description": "High-cushion road-running shoe with a soft, supportive ride for daily miles.",
        "features": "High cushioning, soft supportive ride, road-running design",
        "use_case": "Daily road running and comfortable miles",
        "is_new": True, "demo_data": True,   # rating / reviews / sizes / stock are DEMO values; price = catalogue PDF indicative price
        "image": "https://www.nike.ae/dw/image/v2/BDVB_PRD/on/demandware.static/-/Sites-akeneo-master-catalog/default/dwe63a9e23/nk/a65/a/2/0/a/f/a65a20af_6848_4297_b0d4_d14b55734e43.jpg",                          # link from the women's catalogue PDF
        "page": "",
    },
    {
        "product_id": "NK020", "name": "Nike Shox TL", "category": "Lifestyle", "gender": "Women",
        "price": 15995, "old_price": 15995, "rating": 4.5, "reviews": 100, "sizes": "4,5,6,7,8,9", "stock": 10,
        "description": "Distinctive futuristic sneaker with the signature Shox column cushioning system.",
        "features": "Futuristic design, signature Shox column cushioning",
        "use_case": "Statement everyday wear",
        "is_new": True, "demo_data": True,   # rating / reviews / sizes / stock are DEMO values; price = catalogue PDF indicative price
        "image": "https://static.nike.com/a/images/t_web_pw_592_v2/f_auto/u_9ddf04c7-2a9a-4d76-add1-d15af8f0263d%2Cc_scale%2Cfl_relative%2Cw_1.0%2Ch_1.0%2Cfl_layer_apply/l1t4slpd4xlbotxs4pyr/W%2BNIKE%2BSHOX%2BTL.png",                          # link from the women's catalogue PDF
        "page": "",
    },
]

# Paste a direct image link here to override a product's photo, e.g. {"NK014": "https://static.nike.com/.../image.png"}
IMAGE_OVERRIDES = {}
_ov_file = ASSET_DIR / "image_overrides.json"        # optional file with extra overrides (same format)
if _ov_file.exists():
    try:
        IMAGE_OVERRIDES.update(json.loads(_ov_file.read_text()))
    except Exception:
        pass

# If the automatic colour detection gets a shoe wrong, fix it here, e.g. {"NK004": "Black"}
COLOR_OVERRIDES = {}

REQUIRED_FIELDS = ("product_id", "name", "category", "gender", "price", "old_price", "rating", "reviews",
                   "sizes", "stock", "description", "features", "use_case")


def validate_catalog(products):
    """Fail early on duplicate IDs, missing fields or impossible numbers."""
    seen, problems = set(), []
    for p in products:
        pid = p.get("product_id", "?")
        if pid in seen:
            problems.append(f"duplicate product_id {pid}")
        seen.add(pid)
        for field in REQUIRED_FIELDS:
            if p.get(field) in (None, ""):
                problems.append(f"{pid}: missing {field}")
        if p.get("gender") not in ("Men", "Women", "Unisex"):
            problems.append(f"{pid}: gender must be Men, Women or Unisex")
        if not isinstance(p.get("price"), (int, float)) or p["price"] <= 0:
            problems.append(f"{pid}: bad price")
        if isinstance(p.get("price"), (int, float)) and isinstance(p.get("old_price"), (int, float)) and p["old_price"] < p["price"]:
            problems.append(f"{pid}: old_price is lower than price")
        if not all(s.strip().isdigit() for s in str(p.get("sizes", "")).split(",")):
            problems.append(f"{pid}: sizes must be a comma separated list of numbers")
    if problems:
        raise ValueError("Catalogue problems: " + "; ".join(problems))


validate_catalog(PRODUCTS)


def build_catalog():
    """Build the DataFrame. Colour: override > colour detected from the photo > colour hint > Multicolor."""
    detected = {}
    path = ASSET_DIR / "colors.json"
    if path.exists():
        try:
            detected = json.loads(path.read_text())
        except Exception:
            detected = {}
    rows = []
    for p in PRODUCTS:
        row = dict(p)
        row.setdefault("page", "")
        row.setdefault("is_new", False)
        row.setdefault("demo_data", False)
        row["color"] = (COLOR_OVERRIDES.get(p["product_id"]) or detected.get(p["product_id"])
                        or p.get("color_hint") or "Multicolor")
        row["discount"] = round(100 * (p["old_price"] - p["price"]) / p["old_price"], 1) if p["old_price"] > p["price"] else 0.0
        rows.append(row)
    return pd.DataFrame(rows)


df = build_catalog()


def products():
    """The catalogue as a list of plain dicts."""
    return df.to_dict(orient="records")


def get_product(product_id):
    """Return one product dict, or None for an unknown id."""
    match = df[df["product_id"] == str(product_id).upper().strip()]
    return None if match.empty else match.iloc[0].to_dict()


def sizes_of(product):
    return [s.strip() for s in str(product["sizes"]).split(",") if s.strip()]


def default_size(product):
    sizes = sizes_of(product)
    return sizes[len(sizes) // 2]


def on_sale(product):
    return product["discount"] >= SALE_MIN_DISCOUNT


# =============================================================================
# IMAGES  (the website only ever shows local files or a built-in placeholder, so a broken-image icon cannot appear)
# =============================================================================

def has_real_image(product_id):
    return (ASSET_DIR / f"{product_id}.webp").exists()


def placeholder_uri(label="NIKEE"):
    """A branded 'image coming soon' picture, embedded as an SVG data URI."""
    label = re.sub(r"[<>&\"']", "", str(label))[:38]
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 800 600">'
        '<defs><radialGradient id="g" cx="50%" cy="38%" r="75%"><stop offset="0" stop-color="#F6F7F2"/>'
        '<stop offset="1" stop-color="#D9DDD3"/></radialGradient></defs>'
        '<rect width="800" height="600" fill="url(#g)"/>'
        '<path d="M170 400 C230 400 250 300 320 290 C390 340 470 330 520 300 C600 300 650 360 650 400 Z" '
        'fill="#0A0D10" opacity="0.10"/>'
        '<text x="400" y="278" text-anchor="middle" font-family="Arial Black,Arial,sans-serif" font-size="64" '
        'font-style="italic" font-weight="900" fill="#0A0D10">NIKE<tspan fill="#8BB200">E</tspan></text>'
        f'<text x="400" y="440" text-anchor="middle" font-family="Arial,sans-serif" font-size="30" font-weight="700" '
        f'fill="#33404F">{label}</text>'
        '<text x="400" y="486" text-anchor="middle" font-family="Arial,sans-serif" font-size="22" fill="#66727F" '
        'letter-spacing="3">PHOTO COMING SOON</text></svg>'
    )
    return "data:image/svg+xml;utf8," + urllib.parse.quote(svg)


@lru_cache(maxsize=512)
def _file_uri(path_str, mtime):
    import base64
    return "data:image/webp;base64," + base64.b64encode(Path(path_str).read_bytes()).decode()


def image_uri(product_id, name=""):
    """data: URI of the downloaded product photo, or the placeholder when no photo file exists."""
    path = ASSET_DIR / f"{product_id}.webp"
    try:
        if path.exists():
            return _file_uri(str(path), path.stat().st_mtime_ns)
    except OSError:
        pass
    return placeholder_uri(name or product_id)


def proxy_url(url):
    """Public image proxy (wsrv.nl): a second route to the same photo when a shop blocks direct hot-linking."""
    return "https://wsrv.nl/?w=1200&url=" + urllib.parse.quote(str(url), safe="")


def remote_sources(product_id):
    """Photo links of a product: IMAGE_OVERRIDES first, then the catalogue link (the PDF's 'View shoe photo' link)."""
    product = get_product(product_id) or {}
    links = []
    ov = IMAGE_OVERRIDES.get(str(product_id))
    for link in ([ov] if isinstance(ov, str) else list(ov or [])):
        if link:
            links.append(link)
    if product.get("image"):
        links.append(product["image"])
    return list(dict.fromkeys(links))


def _css_url(u):
    u = str(u).strip().replace("\\", "%5C").replace('"', "%22").replace("\n", "").replace(" ", "%20")
    return f'url("{u}")'


def image_css(product_id, name=""):
    """
    CSS `background-image` value for a product photo (cards, hero, wishlist, cart, checkout all use it):
      1. the downloaded 800x600 WebP, embedded as a data: URI (fast, offline-safe);
      2. otherwise the photo link itself (+ the same link through the image proxy), loaded by the visitor's browser,
         so the shoe is still visible when the notebook could not download it;
      3. otherwise the branded placeholder. A background-image can never show a broken-image icon.
    """
    if has_real_image(product_id):
        return _css_url(image_uri(product_id, name))
    sources = remote_sources(product_id)
    if sources:
        layers = []
        for link in sources[:2]:
            layers += [_css_url(link), _css_url(proxy_url(link))]
        return ", ".join(layers)
    return _css_url(image_uri(product_id, name))


# =============================================================================
# SEARCH + NAVIGATION FILTERS
# =============================================================================

SEARCH_STOPWORDS = {"nike", "shoe", "shoes", "sneaker", "sneakers", "trainer", "trainers", "footwear", "for", "the", "a",
                    "an", "in", "and", "with", "of", "me", "show", "find", "my", "some", "any", "best", "please", "i", "want"}
GENDER_WORDS = {"women": "Women", "woman": "Women", "womens": "Women", "ladies": "Women", "lady": "Women",
                "female": "Women", "girls": "Women", "men": "Men", "man": "Men", "mens": "Men", "male": "Men",
                "boys": "Men", "unisex": "Unisex"}
CATEGORY_WORDS = {"running": "Running", "run": "Running", "runner": "Running", "runners": "Running",
                  "lifestyle": "Lifestyle", "basketball": "Basketball", "training": "Training", "gym": "Training"}
COLOR_NAMES = {"black", "white", "grey", "beige", "brown", "red", "orange", "yellow", "green", "blue", "purple", "pink",
               "multicolor"}
COLOR_ALIASES = {"gray": "grey", "multicolour": "multicolor", "multicolored": "multicolor", "tan": "beige"}
SALE_WORDS = {"sale", "discount", "discounted", "deal", "deals", "offer", "offers"}
NEW_WORDS = {"new", "newest", "arrivals"}

POPULAR_SEARCHES = ["Nike Air Max", "Women's running shoes", "Nike Dunk Low", "Lifestyle shoes", "White sneakers", "Sale"]


def _tokens(text):
    text = str(text).lower().replace("’", "'")
    text = re.sub(r"'s\b", "", text)          # women's -> women
    text = text.replace("'", "")              # '77 -> 77
    return re.findall(r"[a-z0-9]+", text)


def _words(text):
    return _tokens(text)


def search_catalog(query, frame=None):
    """
    Search by name, category, gender, colour or keywords. Every word must match (AND).
      - gender words filter by gender ("women" also includes Unisex shoes, "men" also includes Unisex)
      - category words (running, lifestyle, basketball, training) filter by category
      - colour words filter by colour; "sale" / "new" filter by discount / new arrivals
      - every other word is matched against the start of any word in the name, description, features and use case
    Returns a DataFrame sorted by relevance, then rating. An empty / blank query returns no rows.
    """
    frame = df if frame is None else frame
    tokens = _tokens(query or "")
    if not tokens:
        return frame.iloc[0:0].copy()

    genders, cats, colors, keywords = set(), set(), set(), []
    want_sale = want_new = False
    for t in tokens:
        t = COLOR_ALIASES.get(t, t)
        if t in SEARCH_STOPWORDS:
            continue
        if t in GENDER_WORDS:
            genders.add(GENDER_WORDS[t])
        elif t in CATEGORY_WORDS:
            cats.add(CATEGORY_WORDS[t])
        elif t in COLOR_NAMES:
            colors.add(t)
        elif t in SALE_WORDS:
            want_sale = True
        elif t in NEW_WORDS:
            want_new = True
        else:
            keywords.append(t)

    rows = []
    for rec in frame.to_dict(orient="records"):
        if genders:
            allowed = set(genders)
            if allowed & {"Men", "Women"}:
                allowed.add("Unisex")
            if rec["gender"] not in allowed:
                continue
        if cats and rec["category"] not in cats:
            continue
        if colors and str(rec["color"]).lower() not in colors:
            continue
        if want_sale and rec["discount"] < SALE_MIN_DISCOUNT:
            continue
        if want_new and not rec["is_new"]:
            continue

        name_words = _words(rec["name"])
        other_words = _words(" ".join([rec["description"], rec["features"], rec["use_case"], rec["category"], rec["color"]]))
        score, ok = 0, True
        for k in keywords:
            def hit(words):
                return any((w == k) if k.isdigit() else w.startswith(k) for w in words)
            if hit(name_words):
                score += 3
            elif hit(other_words):
                score += 1
            else:
                ok = False
                break
        if ok:
            rows.append((score, rec["rating"], rec))

    rows.sort(key=lambda r: (-r[0], -r[1]))
    return pd.DataFrame([r[2] for r in rows], columns=frame.columns)


NAV_FILTERS = {
    "all": "All shoes",
    "new": "New Arrivals",
    "men": "Men",
    "women": "Women",
    "running": "Running",
    "lifestyle": "Lifestyle",
    "basketball": "Basketball",
    "training": "Training",
    "sale": "Sale",
}


def filter_catalog(key, frame=None):
    """Products for a navigation item. Men / Women also include Unisex shoes."""
    frame = df if frame is None else frame
    if key == "new":
        out = frame[frame["is_new"]]
    elif key == "men":
        out = frame[frame["gender"].isin(["Men", "Unisex"])]
    elif key == "women":
        out = frame[frame["gender"].isin(["Women", "Unisex"])]
    elif key in ("running", "lifestyle", "basketball", "training"):
        out = frame[frame["category"].str.lower() == key]
    elif key == "sale":
        out = frame[frame["discount"] >= SALE_MIN_DISCOUNT]
    else:
        out = frame
    return out.copy()


SORT_OPTIONS = ["Featured", "Price: low to high", "Price: high to low", "Top rated", "Biggest discount"]


def sort_products(frame, how):
    if how == "Price: low to high":
        return frame.sort_values(["price", "name"])
    if how == "Price: high to low":
        return frame.sort_values(["price", "name"], ascending=[False, True])
    if how == "Top rated":
        return frame.sort_values(["rating", "reviews"], ascending=False)
    if how == "Biggest discount":
        return frame.sort_values(["discount", "rating"], ascending=False)
    return frame


# =============================================================================
# PRODUCT OVERVIEW  (the "is this the right shoe for me?" page)
# Written from the product descriptions in your two PDFs plus general footwear guidance.
# It makes NO claim about materials, weight, exact fit or technology that the catalogue does not state.
# Both versions of one model (e.g. the men's and women's Air Force 1 '07) share the same overview, keyed by model name.
# =============================================================================

SIZE_TIP = ("Nike sizing can vary a little by model. If you are between sizes or have wider feet, "
            "check Nike's official size guide before you buy.")

OVERVIEWS = {
    "Nike Air Force 1 '07": {
        "type": "Everyday sneaker", "tagline": "The everyday classic",
        "overview": "A basketball-inspired icon that became one of the most worn everyday sneakers. Its clean, uncluttered look works with almost any outfit, which is why it is especially popular in white.",
        "highlights": [("Classic silhouette", "A recognisable design that does not date."),
                       ("Everyday comfort", "Made for daily wear, not just special occasions."),
                       ("Easy to style", "Simple lines that suit jeans, shorts, skirts or dresses."),
                       ("Basketball heritage", "Court-inspired design with a clean, casual finish.")],
        "great_if": ["You want one sneaker that works with most of your wardrobe", "You like a clean, understated look", "You need a dependable pair for daily wear"],
        "keep": ["White and light colours show scuffs and dirt, so expect to wipe them clean", "It is a style shoe, not a running or training shoe"],
        "wear_with": "Jeans, chinos, shorts, skirts and casual dresses."},
    "Nike Dunk Low": {
        "type": "Street-style sneaker", "tagline": "Court heritage, street style",
        "overview": "A basketball-inspired low-top that crossed over into street style. It comes in a very wide range of colourways, so it is easy to find one that suits you.",
        "highlights": [("Low-top court heritage", "A basketball-inspired shape in a casual low cut."),
                       ("Wide colour choice", "Made in many colourways; check this pair's photo and colour tag."),
                       ("Street-style favourite", "Sits well with relaxed, casual outfits."),
                       ("Everyday versatility", "An easy pair to wear day to day.")],
        "great_if": ["You want a retro court look in a low-top", "You enjoy choosing from many colourways", "Your style is casual or streetwear"],
        "keep": ["Colourways change by region and availability, so look at the photo before you buy", "It is a lifestyle shoe: for running, choose a running shoe instead"],
        "wear_with": "Relaxed jeans, shorts, joggers and casual layers."},
    "Nike Air Max 90": {
        "type": "Retro lifestyle sneaker", "tagline": "Retro runner, visible Air",
        "overview": "A retro running-inspired shoe known for its visible Air cushioning and layered detailing. It gives everyday outfits a sporty, retro edge.",
        "highlights": [("Visible Air cushioning", "The Air unit is part of the design you can see."),
                       ("Layered detailing", "Overlays give the upper depth and character."),
                       ("Retro running look", "Sporty heritage styling for everyday wear."),
                       ("Stands out, easy to wear", "Bold enough to notice, simple enough for daily use.")],
        "great_if": ["You like a retro running look", "You want visible Air cushioning", "You want a sneaker that stands out a little"],
        "keep": ["It is a lifestyle shoe: for regular running choose a dedicated running shoe such as the Pegasus or Vomero", "Layered overlays take a little more care to keep clean"],
        "wear_with": "Jeans, cargos, joggers and sporty casual outfits."},
    "Nike Air Max Plus": {
        "type": "Statement lifestyle sneaker", "tagline": "Bold waves, visible Air",
        "overview": "A bold sneaker with wavy overlays and visible Air cushioning. It is a statement shoe for people who want their footwear to be noticed.",
        "highlights": [("Wavy overlays", "The flowing lines across the upper are the signature look."),
                       ("Visible Air cushioning", "An Air unit you can see in the sole."),
                       ("Bold design", "Made to stand out from the crowd."),
                       ("Statement everyday wear", "A casual shoe with a lot of personality.")],
        "great_if": ["You want a statement sneaker", "You like bold, expressive designs", "You build outfits around your shoes"],
        "keep": ["The look is loud and not for everyone, so check the photo", "A casual lifestyle shoe rather than a performance runner"],
        "wear_with": "Simple, plain outfits so the shoe is the focus."},
    "Nike P-6000": {
        "type": "Retro running-style sneaker", "tagline": "Y2K retro runner",
        "overview": "A Y2K-inspired retro runner with layered overlays. It brings an early-2000s running look to everyday outfits.",
        "highlights": [("Retro running style", "An early-2000s runner look."),
                       ("Layered overlays", "Depth and detail across the upper."),
                       ("Y2K inspiration", "Nostalgic styling that suits current streetwear."),
                       ("Everyday wear", "Easy to wear for daily use.")],
        "great_if": ["You like retro runner styling", "You want something lighter-looking than a chunky sneaker", "You wear sneakers every day"],
        "keep": ["It has a running-inspired look, but it is sold here as an everyday style shoe", "For regular road running choose a Pegasus or Vomero"],
        "wear_with": "Jeans, leggings, joggers and relaxed casual outfits."},
    "Nike Zoom Vomero 5": {
        "type": "Retro runner, lifestyle wear", "tagline": "Early-2000s runner, Zoom Air",
        "overview": "A mesh-and-overlay runner with a layered early-2000s look, often worn as a lifestyle sneaker. The women's catalogue lists Zoom Air cushioning for this model.",
        "highlights": [("Mesh-and-overlay upper", "A layered, technical-looking design."),
                       ("Zoom Air cushioning", "Listed in the catalogue for this model."),
                       ("Runner heritage", "Running-inspired design."),
                       ("Lifestyle styling", "Commonly worn as an everyday sneaker.")],
        "great_if": ["You like a technical, layered runner look", "You want a cushioning-focused everyday sneaker", "You wear sneakers daily"],
        "keep": ["It is styled as a lifestyle runner: for training runs, the Pegasus or Vomero 18 are this store's dedicated road-running shoes"],
        "wear_with": "Leggings, joggers, relaxed jeans and sporty casual outfits."},
    "Nike Pegasus Premium": {
        "type": "Performance road-running shoe", "tagline": "High-cushion road runner",
        "overview": "A performance road-running shoe with high cushioning, made for daily training and road miles.",
        "highlights": [("High cushioning", "A cushioned feel for road miles."),
                       ("Road-running design", "Built for pavements and daily runs."),
                       ("Daily training", "Suited to regular running routines."),
                       ("Performance focus", "Chosen for running first, style second.")],
        "great_if": ["You run on roads regularly", "You want a cushioned daily trainer", "You value performance over retro style"],
        "keep": ["It is one of the higher-priced pairs in this store", "Built for running: if you want a casual retro look, see the Lifestyle range"],
        "wear_with": "Running kit, gym wear and athleisure."},
    "Air Jordan 1": {
        "type": "Basketball-heritage sneaker", "tagline": "Iconic basketball silhouette",
        "overview": "An iconic basketball silhouette that is popular in streetwear. A recognisable shape with real sneaker-culture history.",
        "highlights": [("Iconic silhouette", "One of the most recognised sneaker designs."),
                       ("Basketball heritage", "Court roots, street-style reputation."),
                       ("Streetwear favourite", "Popular across streetwear."),
                       ("Recognisable at a glance", "A shoe people notice.")],
        "great_if": ["You love sneaker culture and heritage", "You want a recognisable streetwear classic", "You build outfits around your shoes"],
        "keep": ["It is one of the higher-priced pairs in this store", "Basketball-inspired style: for running choose a running shoe"],
        "wear_with": "Jeans, cargos and streetwear layers."},
    "Nike Cortez": {
        "type": "Retro classic sneaker", "tagline": "Lightweight retro classic",
        "overview": "A lightweight retro classic with a slim profile. A good fit if you prefer a sleeker, lower-profile look to a chunky sneaker.",
        "highlights": [("Lightweight", "Described as a lightweight classic."),
                       ("Slim profile", "A sleeker look than chunky Air Max styles."),
                       ("Retro classic", "Vintage running-style heritage."),
                       ("Easy everyday wear", "Simple and casual.")],
        "great_if": ["You prefer a slim, low-profile sneaker", "You like a vintage look", "You want a lighter-looking everyday pair"],
        "keep": ["The slim design gives a less chunky look than Air Max styles", "A style shoe; not meant for performance running"],
        "wear_with": "Straight jeans, chinos, skirts and dresses."},
    "Nike Blazer Mid '77": {
        "type": "Vintage mid-top sneaker", "tagline": "Vintage mid-top",
        "overview": "A vintage basketball-inspired mid-top sneaker with a retro street look.",
        "highlights": [("Mid-top shape", "Sits higher than a low-top, with a vintage feel."),
                       ("Vintage basketball inspiration", "Retro court styling."),
                       ("Street style", "A relaxed street look."),
                       ("Retro character", "A throwback design.")],
        "great_if": ["You like mid-top sneakers", "You want a vintage look", "Your style is retro street"],
        "keep": ["A mid-top suits some outfits better than others, so think about how you wear your trousers", "A lifestyle shoe rather than a performance shoe"],
        "wear_with": "Straight or tapered jeans, cuffed trousers and skirts."},
    "Nike Air Max Muse": {
        "type": "Modern lifestyle sneaker", "tagline": "Sculpted Air Max style",
        "overview": "A bold modern lifestyle sneaker with sculpted lines and a distinctive Air Max profile.",
        "highlights": [("Sculpted lines", "A shaped, modern upper."),
                       ("Air Max profile", "A distinctive Air Max silhouette."),
                       ("Modern look", "A newer take on the Air Max style."),
                       ("Bold everyday style", "Made to be noticed.")],
        "great_if": ["You want a modern take on Air Max", "You like sculpted, futuristic shapes", "You want your sneakers to stand out"],
        "keep": ["The look is bold, so check the photo to be sure it suits you", "A lifestyle shoe, not a running shoe"],
        "wear_with": "Minimal outfits that let the shoe stand out."},
    "Nike Pegasus 42": {
        "type": "Road-running shoe", "tagline": "Responsive everyday runner",
        "overview": "A road-running shoe designed for responsive cushioning during everyday runs.",
        "highlights": [("Responsive cushioning", "Designed for a responsive feel."),
                       ("Road-running design", "Made for roads and pavements."),
                       ("Everyday runs", "Suited to regular running."),
                       ("Dependable trainer", "A practical daily running shoe.")],
        "great_if": ["You run regularly on roads", "You want a daily trainer", "You want responsive cushioning"],
        "keep": ["For softer, higher cushioning over daily miles, also look at the Vomero 18", "For a casual retro look, see the Lifestyle range"],
        "wear_with": "Running kit and gym wear."},
    "Air Jordan 1 Low SE": {
        "type": "Basketball-inspired low-top", "tagline": "Jordan style, low-cut",
        "overview": "An iconic basketball-inspired low-top that brings classic Jordan style to casual outfits.",
        "highlights": [("Low-top cut", "A lower, easier-to-style shape."),
                       ("Jordan heritage", "Classic Jordan style."),
                       ("Casual-outfit friendly", "Works with everyday outfits."),
                       ("Basketball inspiration", "Court-inspired design.")],
        "great_if": ["You want Jordan style in a low-top", "You prefer low-cut sneakers", "You dress casually"],
        "keep": ["Basketball-inspired styling, not a performance basketball or running shoe"],
        "wear_with": "Jeans, shorts, skirts and dresses."},
    "Nike Vomero 18": {
        "type": "High-cushion road-running shoe", "tagline": "Soft, supportive daily miles",
        "overview": "A high-cushion road-running shoe with a soft, supportive ride for daily miles.",
        "highlights": [("High cushioning", "Cushioned for comfort."),
                       ("Soft, supportive ride", "Aimed at comfortable daily miles."),
                       ("Road-running design", "Made for road use."),
                       ("Daily mileage", "Suited to regular runs.")],
        "great_if": ["You run or walk longer distances", "You put comfort and cushioning first", "You want a daily-mileage shoe"],
        "keep": ["A running shoe: for casual retro styling, choose from the Lifestyle range"],
        "wear_with": "Running kit, gym wear and athleisure."},
    "Nike Shox TL": {
        "type": "Futuristic lifestyle sneaker", "tagline": "Futuristic Shox cushioning",
        "overview": "A distinctive, futuristic sneaker with the signature Shox column cushioning system.",
        "highlights": [("Shox column cushioning", "The signature Shox system."),
                       ("Futuristic design", "A look unlike a standard sneaker."),
                       ("Statement style", "Built to get noticed."),
                       ("Everyday wear", "Wearable as a daily statement shoe.")],
        "great_if": ["You want a one-of-a-kind, futuristic look", "You like technical, early-2000s-style sneakers", "You want a shoe that starts conversations"],
        "keep": ["The design is bold, so check the photo carefully", "A lifestyle shoe, not a running shoe"],
        "wear_with": "Streetwear, relaxed jeans and shorts."},
}


def _split(text):
    return [t.strip().capitalize() if i == 0 else t.strip() for i, t in enumerate(str(text).split(",")) if t.strip()]


def product_overview(product):
    """Everything the product page shows about one shoe. Falls back to the catalogue fields when a model has no entry."""
    data = OVERVIEWS.get(product["name"], {})
    features = [f.strip() for f in str(product["features"]).split(",") if f.strip()]
    return {
        "type": data.get("type", f"{product['category']} shoe"),
        "tagline": data.get("tagline", product["description"]),
        "overview": data.get("overview", product["description"]),
        "highlights": data.get("highlights") or [(f[:1].upper() + f[1:], "") for f in features],
        "great_if": data.get("great_if") or [f"You want {product['use_case'][:1].lower() + product['use_case'][1:]}"],
        "keep": list(data.get("keep") or []) + [SIZE_TIP],
        "wear_with": data.get("wear_with", ""),
    }


def price_facts(product):
    """MRP, saving and shipping line for one shoe."""
    save = max(0, int(product["old_price"] - product["price"]))
    if product["price"] >= FREE_SHIPPING_THRESHOLD:
        ship = "Free shipping on this pair"
    else:
        ship = (f"Free shipping on orders above Rs {FREE_SHIPPING_THRESHOLD:,}; "
                f"otherwise a flat Rs {SHIPPING_FEE} applies")
    return {"mrp": int(product["old_price"]), "price": int(product["price"]), "save": save,
            "discount": product["discount"], "shipping": ship,
            "tax": "GST included in the price" if PRICES_INCLUDE_TAX else f"GST ({GST_RATE:.0%}) added at checkout"}


def stock_message(product):
    """(level, text): level is 'out', 'low' or 'ok'."""
    n = int(product["stock"])
    if n <= 0:
        return "out", "Out of stock"
    if n <= 7:
        return "low", f"Only {n} pairs left"
    return "ok", "In stock"


def similar_products(product_id, n=4):
    """Other shoes a buyer may want to compare: same category first, then same gender, best rated first."""
    base = get_product(product_id)
    if base is None:
        return []
    rest = df[df["product_id"] != base["product_id"]].copy()
    rest["_score"] = ((rest["category"] == base["category"]).astype(int) * 2
                      + rest["gender"].isin([base["gender"], "Unisex"]).astype(int)
                      - (rest["name"] == base["name"]).astype(int) * 3)     # the same model is shown separately
    rest = rest.sort_values(["_score", "rating", "reviews"], ascending=False).head(max(0, int(n)))
    return rest.drop(columns="_score").to_dict(orient="records")


def other_versions(product_id):
    """The same model in another gender listing (e.g. men's / women's Air Force 1 '07)."""
    base = get_product(product_id)
    if base is None:
        return []
    return df[(df["name"] == base["name"]) & (df["product_id"] != base["product_id"])].to_dict(orient="records")


# =============================================================================
# WISHLIST + CART  (plain lists, so they live happily in st.session_state)
# cart line = {"pid": "NK001", "size": "9", "qty": 2}
# =============================================================================

def wishlist_toggle(wishlist, pid):
    """Add or remove a product. Returns 'added', 'removed' or 'invalid'."""
    product = get_product(pid)
    if product is None:
        return "invalid"
    pid = product["product_id"]
    if pid in wishlist:
        wishlist.remove(pid)
        return "removed"
    wishlist.append(pid)
    return "added"


def cart_count(cart):
    """Number of pairs in the cart (sum of quantities)."""
    return sum(line["qty"] for line in cart)


def cart_qty_for(cart, pid):
    return sum(line["qty"] for line in cart if line["pid"] == pid)


def cart_find(cart, pid, size):
    for line in cart:
        if line["pid"] == pid and line["size"] == str(size):
            return line
    return None


def cart_add(cart, pid, size=None, qty=1):
    """Add shoes to the cart. Returns (ok, message). Never allows more than the available stock."""
    product = get_product(pid)
    if product is None:
        return False, "Sorry, that product does not exist."
    pid = product["product_id"]
    try:
        qty = int(qty)
    except (TypeError, ValueError):
        return False, "Invalid quantity."
    if qty < 1:
        return False, "Quantity must be at least 1."
    if product["stock"] <= 0:
        return False, f"{product['name']} is out of stock."
    size = str(size) if size not in (None, "") else default_size(product)
    if size not in sizes_of(product):
        return False, f"Size UK {size} is not available for {product['name']}."
    have = cart_qty_for(cart, pid)
    if have + qty > product["stock"]:
        left = product["stock"] - have
        return False, (f"Only {product['stock']} pairs of {product['name']} in stock"
                       + (f" - you already have {have} in your cart." if have else "."))
    line = cart_find(cart, pid, size)
    if line:
        line["qty"] += qty
    else:
        cart.append({"pid": pid, "size": size, "qty": qty})
    return True, f"{product['name']} (UK {size}) added to your cart."


def cart_set_qty(cart, pid, size, qty):
    """Set a line's quantity (0 removes it). Capped at the available stock. Returns (ok, message)."""
    line = cart_find(cart, pid, size)
    product = get_product(pid)
    if line is None or product is None:
        return False, "That item is no longer in your cart."
    qty = int(qty)
    if qty <= 0:
        cart.remove(line)
        return True, "Item removed."
    others = cart_qty_for(cart, pid) - line["qty"]
    if qty + others > product["stock"]:
        line["qty"] = max(1, product["stock"] - others)
        return False, f"Only {product['stock']} pairs of {product['name']} in stock."
    line["qty"] = qty
    return True, "Quantity updated."


def cart_change_size(cart, pid, old_size, new_size):
    """Change the size of a line; merges with an existing line of that size. Returns (ok, message)."""
    line = cart_find(cart, pid, old_size)
    product = get_product(pid)
    if line is None or product is None:
        return False, "That item is no longer in your cart."
    new_size = str(new_size)
    if new_size not in sizes_of(product):
        return False, f"Size UK {new_size} is not available."
    if new_size == line["size"]:
        return True, "Size unchanged."
    target = cart_find(cart, pid, new_size)
    if target:
        target["qty"] += line["qty"]
        cart.remove(line)
    else:
        line["size"] = new_size
    return True, f"Size changed to UK {new_size}."


def cart_remove(cart, pid, size):
    line = cart_find(cart, pid, size)
    if line is None:
        return False
    cart.remove(line)
    return True


def cart_lines(cart):
    """Cart lines joined with product data. Lines with an unknown product are skipped."""
    out = []
    for line in cart:
        product = get_product(line["pid"])
        if product is None:
            continue
        out.append({**line, "product": product, "line_total": product["price"] * line["qty"]})
    return out


def order_totals(cart):
    """Subtotal, shipping, tax and final payable amount (all in whole rupees)."""
    lines = cart_lines(cart)
    subtotal = sum(l["line_total"] for l in lines)
    shipping = 0 if (not lines or subtotal >= FREE_SHIPPING_THRESHOLD) else SHIPPING_FEE
    if PRICES_INCLUDE_TAX:
        tax = round((subtotal + shipping) * GST_RATE / (1 + GST_RATE))
        total = subtotal + shipping
    else:
        tax = round(subtotal * GST_RATE)
        total = subtotal + shipping + tax
    return {"items": cart_count(cart), "products": len(lines), "subtotal": subtotal, "shipping": shipping,
            "tax": tax, "tax_included": PRICES_INCLUDE_TAX, "total": total,
            "free_shipping_gap": max(0, FREE_SHIPPING_THRESHOLD - subtotal) if lines else 0}


# =============================================================================
# CHECKOUT (demo only: no payment is processed, no card / CVV / UPI data is collected or stored)
# =============================================================================

PAYMENT_METHODS = {
    "cod": "Cash on Delivery",
    "upi": "UPI (demo only)",
    "card": "Card payment (demo only)",
}

INDIAN_STATES = [
    "Andhra Pradesh", "Arunachal Pradesh", "Assam", "Bihar", "Chhattisgarh", "Goa", "Gujarat", "Haryana",
    "Himachal Pradesh", "Jharkhand", "Karnataka", "Kerala", "Madhya Pradesh", "Maharashtra", "Manipur", "Meghalaya",
    "Mizoram", "Nagaland", "Odisha", "Punjab", "Rajasthan", "Sikkim", "Tamil Nadu", "Telangana", "Tripura",
    "Uttar Pradesh", "Uttarakhand", "West Bengal", "Andaman and Nicobar Islands", "Chandigarh",
    "Dadra and Nagar Haveli and Daman and Diu", "Delhi", "Jammu and Kashmir", "Ladakh", "Lakshadweep", "Puducherry",
]

_EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")


def validate_cart(cart):
    """Check the cart is not empty and every line is still valid. Returns a list of problems."""
    if not cart:
        return ["Your cart is empty."]
    problems = []
    for line in cart:
        product = get_product(line["pid"])
        if product is None:
            problems.append(f"Product {line['pid']} no longer exists.")
            continue
        if line["size"] not in sizes_of(product):
            problems.append(f"{product['name']}: size UK {line['size']} is not available.")
        if product["stock"] <= 0:
            problems.append(f"{product['name']} is out of stock.")
        elif cart_qty_for(cart, line["pid"]) > product["stock"]:
            problems.append(f"{product['name']}: only {product['stock']} in stock.")
        if line["qty"] < 1:
            problems.append(f"{product['name']}: quantity must be at least 1.")
    return list(dict.fromkeys(problems))


def validate_checkout(form, cart):
    """Return {field: message} for every problem (an empty dict means the form is valid)."""
    errors = {}
    clean = lambda k: str(form.get(k) or "").strip()

    name = clean("name")
    if len(name) < 2 or not re.search(r"[A-Za-z]", name):
        errors["name"] = "Enter your full name."
    if not _EMAIL_RE.match(clean("email")):
        errors["email"] = "Enter a valid email address."
    phone = re.sub(r"[\s\-]", "", clean("phone"))
    phone = re.sub(r"^(\+91|91|0)(?=\d{10}$)", "", phone)
    if not re.fullmatch(r"[6-9]\d{9}", phone):
        errors["phone"] = "Enter a valid 10-digit Indian mobile number."
    if not clean("house"):
        errors["house"] = "Enter your house / flat number."
    if len(clean("street")) < 3:
        errors["street"] = "Enter your street address."
    if len(clean("city")) < 2:
        errors["city"] = "Enter your city."
    if clean("state") not in INDIAN_STATES:
        errors["state"] = "Select your state."
    if not re.fullmatch(r"[1-9]\d{5}", clean("pin")):
        errors["pin"] = "Enter a valid 6-digit PIN code."
    if clean("country") != "India":
        errors["country"] = "We currently deliver within India only."
    if clean("payment") not in PAYMENT_METHODS:
        errors["payment"] = "Choose a payment method."
    problems = validate_cart(cart)
    if problems:
        errors["cart"] = " ".join(problems)
    return errors


def new_order_id(existing=()):
    """Unique demo order id such as NKE-20261130-7F3A9C."""
    existing = set(existing)
    while True:
        oid = f"NKE-{datetime.now():%Y%m%d}-{secrets.token_hex(3).upper()}"
        if oid not in existing:
            return oid


def place_order(form, cart, existing_ids=()):
    """
    Validate the form and the cart, then build a DEMO order. Returns (order, errors).
    The caller clears the cart only when `errors` is empty.
    Only name, email, mobile, address and the payment *method name* are kept; no payment credentials ever are.
    """
    errors = validate_checkout(form, cart)
    if errors:
        return None, errors
    totals = order_totals(cart)
    items = [{"pid": l["pid"], "name": l["product"]["name"], "size": l["size"], "qty": l["qty"],
              "price": l["product"]["price"], "line_total": l["line_total"]} for l in cart_lines(cart)]
    phone = re.sub(r"^(\+91|91|0)(?=\d{10}$)", "", re.sub(r"[\s\-]", "", str(form["phone"]).strip()))
    order = {
        "order_id": new_order_id(existing_ids),
        "placed_at": datetime.now().strftime("%d %b %Y, %I:%M %p"),
        "items": items,
        "totals": totals,
        "customer": {"name": str(form["name"]).strip(), "email": str(form["email"]).strip(), "phone": phone},
        "address": {k: str(form[k]).strip() for k in ("house", "street", "city", "state", "pin", "country")},
        "payment": PAYMENT_METHODS[form["payment"]],
        "demo": True,
    }
    return order, {}


# =============================================================================
# AGENT TOOLS
# =============================================================================

def _public(record):
    """Remove fields the AI does not need (keeps tool results small)."""
    return {k: v for k, v in record.items() if k not in ("image", "page", "color_hint", "demo_data")}


def _to_number(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _gender_mask(frame, gender):
    """Exact gender match (the old substring match made 'men' also match 'Women'). Unisex suits everyone."""
    g = GENDER_WORDS.get(re.sub(r"[^a-z]", "", str(gender).lower().replace("'s", "")))
    if g is None:
        return pd.Series(True, index=frame.index)
    if g == "Unisex":
        return frame["gender"] == "Unisex"
    return (frame["gender"] == g) | (frame["gender"] == "Unisex")


def search_products(category=None, color=None, gender=None, max_price=None, keyword=None):
    results = df.copy()

    if category:
        results = results[results["category"].str.lower().str.contains(str(category).lower().strip(), na=False)]
    if color:
        results = results[results["color"].str.lower().str.contains(str(color).lower().strip(), na=False)]
    if gender:
        results = results[_gender_mask(results, gender)]
    budget = _to_number(max_price)
    if budget:
        results = results[results["price"] <= budget]
    if keyword:
        k = str(keyword).lower().strip()
        haystack = (results["name"] + " " + results["description"] + " " + results["features"] + " " + results["use_case"]).str.lower()
        results = results[haystack.str.contains(re.escape(k), na=False)]

    return [_public(r) for r in results.to_dict(orient="records")]


def get_product_details(product_id):
    result = df[df["product_id"] == str(product_id).upper().strip()]
    if result.empty:
        return {"error": "Product not found"}
    record = result.iloc[0].to_dict()
    info = product_overview(record)
    out = _public(record)
    out.update({"tagline": info["tagline"], "overview": info["overview"], "best_for": info["great_if"],
                "keep_in_mind": info["keep"], "wear_with": info["wear_with"]})
    return out


def check_inventory(product_id, size):
    result = df[df["product_id"] == str(product_id).upper().strip()]
    if result.empty:
        return {"available": False, "message": "Product not found"}

    product = result.iloc[0]
    match = re.search(r"\d+(\.\d+)?", str(size))
    wanted = match.group(0) if match else str(size)
    available_sizes = [x.strip() for x in product["sizes"].split(",")]

    if wanted not in available_sizes:
        return {"available": False, "message": f"Size {wanted} is not available",
                "available_sizes": available_sizes}
    if product["stock"] <= 0:
        return {"available": False, "message": "Product is out of stock"}

    return {"available": True, "product": product["name"], "size": wanted,
            "stock": int(product["stock"]), "message": "Product is available"}


def recommend_products(category=None, max_price=None, color=None, gender=None, top_n=3):
    results = search_products(category=category, color=color, gender=gender, max_price=max_price)
    results = sorted(results, key=lambda x: (x["rating"], -x["price"]), reverse=True)
    try:
        top_n = int(top_n or 3)
    except (TypeError, ValueError):
        top_n = 3
    return results[:max(1, top_n)]


TOOLS = [
    {"type": "function", "function": {
        "name": "search_products",
        "description": "Search the NIKEE catalogue by category (Running, Lifestyle, Basketball, Training), colour, gender (Men, Women), maximum price in rupees, or a keyword such as a model name.",
        "parameters": {"type": "object", "properties": {
            "category": {"type": "string"}, "color": {"type": "string"}, "gender": {"type": "string"},
            "max_price": {"type": "number"}, "keyword": {"type": "string"}}, "required": []}}},
    {"type": "function", "function": {
        "name": "get_product_details",
        "description": "Get detailed information about one product using its product_id.",
        "parameters": {"type": "object", "properties": {"product_id": {"type": "string"}}, "required": ["product_id"]}}},
    {"type": "function", "function": {
        "name": "check_inventory",
        "description": "Check whether a product is available in a requested size.",
        "parameters": {"type": "object", "properties": {
            "product_id": {"type": "string"}, "size": {"type": "string"}}, "required": ["product_id", "size"]}}},
    {"type": "function", "function": {
        "name": "recommend_products",
        "description": "Recommend the best-rated products that match the customer's preferences.",
        "parameters": {"type": "object", "properties": {
            "category": {"type": "string"}, "max_price": {"type": "number"}, "color": {"type": "string"},
            "gender": {"type": "string"}, "top_n": {"type": "integer"}}, "required": []}}},
]


def execute_tool(name, arguments):
    try:
        if name == "search_products":
            return search_products(arguments.get("category"), arguments.get("color"), arguments.get("gender"),
                                   arguments.get("max_price"), arguments.get("keyword"))
        if name == "get_product_details":
            return get_product_details(arguments["product_id"])
        if name == "check_inventory":
            return check_inventory(arguments["product_id"], arguments["size"])
        if name == "recommend_products":
            return recommend_products(arguments.get("category"), arguments.get("max_price"), arguments.get("color"),
                                      arguments.get("gender"), arguments.get("top_n", 3))
    except KeyError as exc:
        return {"error": f"Missing argument: {exc}"}
    return {"error": "Unknown tool"}


# =============================================================================
# SHOPPING AGENT
# =============================================================================

SYSTEM_PROMPT = f"""
You are {BRAND} AI, a premium retail shopping agent for the {BRAND} sneaker store.

You help customers find sneakers for men and women: running, lifestyle and basketball shoes.

Available tools: search_products, get_product_details, check_inventory, recommend_products.

Rules:
1. Use tools whenever product information is required.
2. Never invent product information, prices, stock or sizes. Prices are in Indian rupees (₹).
3. If the customer gives a size, check inventory for the products you recommend.
4. Recommend products based on the customer's requirements and explain why each one suits them.
5. If nothing matches, say so honestly and suggest the closest alternative from the catalogue.
6. Ask a short clarifying question if important information is missing.
7. Be concise, friendly and professional. You are an AI shopping agent, not just a chatbot.
8. You cannot place orders or take payments. Tell customers to use the cart and checkout on the website.
"""

_client = None


def get_client():
    """The Groq key is read from the GROQ_API_KEY environment variable (never hard-coded)."""
    global _client
    if _client is None:
        from groq import Groq
        key = os.environ.get("GROQ_API_KEY")
        if not key:
            raise RuntimeError("GROQ_API_KEY is not configured.")
        _client = Groq(api_key=key)
    return _client


def run_agent(request, history=None, max_iterations=6, verbose=False):
    """Returns (answer, trace). Never raises: problems are returned as a friendly message."""
    messages = [{"role": "system", "content": SYSTEM_PROMPT}]
    messages.extend(history or [])
    messages.append({"role": "user", "content": request})
    trace = []

    try:
        client = get_client()
        for _ in range(max_iterations):
            response = client.chat.completions.create(
                model=MODEL, messages=messages, tools=TOOLS, tool_choice="auto", temperature=0.2)
            message = response.choices[0].message

            if not message.tool_calls:
                return (message.content or "Sorry, I could not generate an answer."), trace

            messages.append({
                "role": "assistant",
                "content": message.content or "",
                "tool_calls": [{"id": c.id, "type": "function",
                                "function": {"name": c.function.name, "arguments": c.function.arguments}}
                               for c in message.tool_calls],
            })
            for call in message.tool_calls:
                try:
                    arguments = json.loads(call.function.arguments or "{}")
                except json.JSONDecodeError:
                    arguments = {}
                result = execute_tool(call.function.name, arguments)
                if verbose:
                    print(f"🔧 {call.function.name} {arguments}")
                trace.append({"tool": call.function.name, "arguments": arguments, "result": result})
                messages.append({"role": "tool", "tool_call_id": call.id, "name": call.function.name,
                                 "content": json.dumps(result, default=str)})
        return "I could not complete your request. Please try rephrasing it.", trace

    except RuntimeError as exc:
        return f"⚠️ The AI shopper is offline: {exc}", trace
    except Exception as exc:
        return f"⚠️ The AI request failed ({type(exc).__name__}). Please try again in a moment.", trace