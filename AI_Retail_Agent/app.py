import os
import sys
import html
from pathlib import Path

import streamlit as st

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import nikee_core as core
from nikee_core import BRAND, ASSET_DIR


# ============================================================
# PAGE CONFIG
# ============================================================

st.set_page_config(
    page_title=f"{BRAND} | AI Shopping",
    page_icon="👟",
    layout="wide",
    initial_sidebar_state="collapsed",
)

# Optional: paste any photo URL here to use it as a faint hero background photo.
HERO_BACKGROUND_URL = ""
SLIDE_SECONDS = 3.2
HERO_SLIDES = 8

esc = html.escape

PRODUCTS = core.products()
BY_ID = {p["product_id"]: p for p in PRODUCTS}

COLOR_HEX = {
    "Black": "#16181d", "White": "#f2f2f0", "Grey": "#8a8f98", "Beige": "#d8c3a0", "Brown": "#7a5233",
    "Red": "#d2232a", "Orange": "#f26d21", "Yellow": "#f2d024", "Green": "#2f9e4f", "Blue": "#2a55d6",
    "Purple": "#7c3fb5", "Pink": "#f08ab0",
    "Multicolor": "linear-gradient(135deg,#d2232a,#f2d024,#2a55d6)",
}


def inr(amount):
    return f"₹{int(amount):,}"


# every widget key on a page is made unique (Streamlit raises an error on duplicates)
_USED_KEYS = set()


def ukey(base):
    key, n = base, 1
    while key in _USED_KEYS:
        n += 1
        key = f"{base}_{n}"
    _USED_KEYS.add(key)
    return key


# ============================================================
# SESSION STATE  (cart, wishlist, page, orders: kept across reruns)
# ============================================================

st.session_state.setdefault("messages", [])
st.session_state.setdefault("cart", [])               # [{"pid", "size", "qty"}]
st.session_state.setdefault("wishlist", [])           # [pid, ...]
st.session_state.setdefault("page", "home")           # home | browse | search | product | wishlist | cart | checkout | confirmation | ai
st.session_state.setdefault("filter_key", "all")      # which navigation filter the browse page shows
st.session_state.setdefault("search_q", "")
st.session_state.setdefault("orders", [])
st.session_state.setdefault("last_order", None)
st.session_state.setdefault("checkout_errors", {})
st.session_state.setdefault("detail_pid", None)       # which shoe the product overview page shows
st.session_state.setdefault("back_to", ("home", "all"))  # where the Back button on the product page returns to
st.session_state.setdefault("scroll_top", False)      # True right after a page change: the page scrolls back to the top


# ============================================================
# CALLBACKS
# ============================================================

def go(page, filter_key=None):
    st.session_state.page = page
    st.session_state.scroll_top = True
    if filter_key is not None:
        st.session_state.filter_key = filter_key


def open_product(pid):
    """Open the overview page of one shoe. Remembers where we came from so Back returns there."""
    ss = st.session_state
    if ss.page != "product":
        ss.back_to = (ss.page, ss.filter_key)
    ss.detail_pid = pid
    ss.page = "product"
    ss.scroll_top = True


def back_from_product():
    page, fkey = st.session_state.back_to
    go(page if page != "product" else "browse", fkey)


def add_selected_size(pid, buy_now=False):
    """Add-to-cart / Buy-now on the product page: uses the size picked in the size box."""
    product = core.get_product(pid)
    if product is None:
        st.toast("That product does not exist.", icon="⚠️")
        return
    size = st.session_state.get(f"pd_size_{pid}") or core.default_size(product)
    ok, msg = core.cart_add(st.session_state.cart, pid, size)
    st.toast(msg, icon="🛒" if ok else "⚠️")
    if ok and buy_now:
        go("checkout")


def ask_ai_about(pid):
    product = core.get_product(pid)
    if product is not None:
        st.session_state.pending_prompt = (f"Tell me about the {product['name']} ({product['product_id']}): "
                                           "who is it best for and what should I keep in mind before buying?")
        go("ai")


def submit_search():
    if st.session_state.search_q.strip():
        st.session_state.page = "search"


def open_search():
    st.session_state.page = "search"


def set_search(text):
    st.session_state.search_q = text
    st.session_state.page = "search"


def clear_search():
    st.session_state.search_q = ""
    st.session_state.page = "home"


def add_to_cart(pid, size=None):
    ok, msg = core.cart_add(st.session_state.cart, pid, size)
    st.toast(msg, icon="🛒" if ok else "⚠️")


def toggle_wishlist(pid):
    result = core.wishlist_toggle(st.session_state.wishlist, pid)
    name = BY_ID.get(pid, {}).get("name", "Product")
    if result == "added":
        st.toast(f"{name} saved to your wishlist", icon="❤️")
    elif result == "removed":
        st.toast(f"{name} removed from your wishlist", icon="💔")
    else:
        st.toast("That product does not exist.", icon="⚠️")


def move_to_cart(pid):
    product = core.get_product(pid)
    if product is None:
        st.session_state.wishlist[:] = [p for p in st.session_state.wishlist if p != pid]
        st.toast("That product no longer exists.", icon="⚠️")
        return
    size = st.session_state.get(f"wl_size_{pid}") or core.default_size(product)
    ok, msg = core.cart_add(st.session_state.cart, pid, size)
    if ok:
        st.session_state.wishlist[:] = [p for p in st.session_state.wishlist if p != pid]
    st.toast(msg if not ok else f"{product['name']} moved to your cart", icon="🛒" if ok else "⚠️")


def clear_wishlist():
    st.session_state.wishlist.clear()


def cart_qty_change(pid, size, delta):
    line = core.cart_find(st.session_state.cart, pid, size)
    if line is None:
        return
    ok, msg = core.cart_set_qty(st.session_state.cart, pid, size, line["qty"] + delta)
    if not ok:
        st.toast(msg, icon="⚠️")


def cart_size_changed(pid, old_size, widget_key):
    new_size = st.session_state.get(widget_key)
    ok, msg = core.cart_change_size(st.session_state.cart, pid, old_size, new_size)
    st.toast(msg, icon="👟" if ok else "⚠️")


def cart_remove(pid, size):
    if core.cart_remove(st.session_state.cart, pid, size):
        st.toast(f"{BY_ID.get(pid, {}).get('name', 'Item')} removed from your cart", icon="🗑️")


def clear_cart():
    st.session_state.cart.clear()


def set_prompt(text):
    st.session_state.pending_prompt = text


def clear_chat():
    st.session_state.messages = []


def place_order():
    """Runs when the checkout form is submitted: validate, build the DEMO order, then (and only then) clear the cart."""
    ss = st.session_state
    form = {k: ss.get(f"co_{k}") for k in ("name", "email", "phone", "house", "street", "city", "state", "pin", "country")}
    form["payment"] = ss.get("co_payment")
    order, errors = core.place_order(form, ss.cart, existing_ids=[o["order_id"] for o in ss.orders])
    if errors:
        ss.checkout_errors = errors
        st.toast("Please fix the highlighted problems and try again.", icon="⚠️")
        return
    ss.checkout_errors = {}
    ss.orders.append(order)
    ss.last_order = order
    ss.cart.clear()                       # cleared only after the demo order is confirmed
    ss.page = "confirmation"


# ============================================================
# GLOBAL CSS  -  "MIDNIGHT VOLT" THEME (nikee_theme.css) + product photos
# ============================================================

@st.cache_data(show_spinner=False)
def load_css(stamp):
    return (HERE / "nikee_theme.css").read_text(encoding="utf-8")


@st.cache_data(show_spinner=False)
def photo_css(stamp):
    """One CSS rule per product photo (embedded once, reused by every card, the hero, the wishlist and the cart).
    core.image_css: downloaded WebP -> the photo link loaded by your browser -> branded placeholder."""
    rules = [f'.pimg-{p["product_id"]}{{background-image:{core.image_css(p["product_id"], p["name"])};}}'
             for p in PRODUCTS]
    return "\n".join(rules)


def _stamp(path):
    try:
        return Path(path).stat().st_mtime_ns
    except OSError:
        return 0


st.markdown(f"<style>\n{load_css(_stamp(HERE / 'nikee_theme.css'))}\n</style>", unsafe_allow_html=True)
st.markdown(
    f"<style>\n{photo_css(tuple((p['product_id'], _stamp(ASSET_DIR / (p['product_id'] + '.webp'))) for p in PRODUCTS))}\n</style>",
    unsafe_allow_html=True,
)


# ============================================================
# HERO CAROUSEL ANIMATION (built for the number of slides)
# ============================================================

HERO_ITEMS = sorted(PRODUCTS, key=lambda p: (p["rating"], p["reviews"]), reverse=True)[:HERO_SLIDES]
N = len(HERO_ITEMS)
window = 100 / N
cycle = round(N * SLIDE_SECONDS, 2)

st.markdown(
    f"""
<style>
.slide .pimg, .slide .cap, .slide .shadow {{ animation: heroSlide {cycle}s ease-in-out infinite; animation-delay: var(--d); }}
@keyframes heroSlide {{
    0%                  {{ opacity: 0; transform: translateX(34px) scale(0.95); }}
    {window * 0.12:.2f}%  {{ opacity: 1; transform: none; }}
    {window * 0.90:.2f}%  {{ opacity: 1; transform: none; }}
    {window:.2f}%         {{ opacity: 0; transform: translateX(-34px) scale(0.95); }}
    100%                {{ opacity: 0; }}
}}
</style>
    """,
    unsafe_allow_html=True,
)


# ============================================================
# PROMOTIONAL BAR + NAVIGATION (every item is a real button)
# ============================================================

def render_topbar():
    st.html("""
<div class="topbar">
    FREE SHIPPING ON ORDERS OVER ₹5,000
    &nbsp; • &nbsp;
    EASY 30-DAY RETURNS
    &nbsp; • &nbsp;
    AI-POWERED PERSONAL SHOPPER
</div>
""")


NAV_ITEMS = [
    ("Home", "home", None, "home"),
    ("All Shoes", "browse", "all", "all"),
    ("New Arrivals", "browse", "new", "new"),
    ("Men", "browse", "men", "men"),
    ("Women", "browse", "women", "women"),
    ("Running", "browse", "running", "running"),
    ("Lifestyle", "browse", "lifestyle", "lifestyle"),
    ("Basketball", "browse", "basketball", "basketball"),
    ("Sale", "browse", "sale", "sale"),
    ("AI Shopper", "ai", None, "ai"),
]


def render_navbar():
    page, fkey = st.session_state.page, st.session_state.filter_key
    wish_n = len(st.session_state.wishlist)
    cart_n = core.cart_count(st.session_state.cart)

    with st.container(key="navbar"):
        c_logo, c_search, c_btn, c_wish, c_cart = st.columns([1.3, 3.4, 1.0, 1.25, 1.2])
        with c_logo:
            st.html('<div class="logo">NIKE<span>E</span></div>')
        with c_search:
            st.text_input("Search shoes", key="search_q", on_change=submit_search, label_visibility="collapsed",
                          placeholder="Search shoes: Air Max, women's running, white...")
        with c_btn:
            st.button("🔍 Search", key="nav_search", on_click=open_search,
                      type="primary" if page == "search" else "secondary")
        with c_wish:
            st.button(f"♡ Wishlist · {wish_n}", key="nav_wishlist", on_click=go, args=("wishlist",),
                      type="primary" if page == "wishlist" else "secondary")
        with c_cart:
            st.button(f"🛒 Cart · {cart_n}", key="nav_cart", on_click=go, args=("cart",),
                      type="primary" if page in ("cart", "checkout") else "secondary")

        cols = st.columns(len(NAV_ITEMS))
        for col, (label, target, fk, slug) in zip(cols, NAV_ITEMS):
            active = (page == target) if fk is None else (page == "browse" and fkey == fk)
            with col:
                st.button(label, key=f"nav_{slug}", on_click=go, args=(target, fk),
                          type="primary" if active else "secondary")


# ============================================================
# PRODUCT CARDS + GRID
# ============================================================

def photo(pid, name, extra_class=""):
    return f'<div class="pimg pimg-{pid} {extra_class}" role="img" aria-label="{esc(name)}"></div>'


def product_card_html(p):
    sale = f'<span class="tag-sale">-{round(p["discount"])}%</span>' if p["discount"] > 0 else ""
    new = '<span class="tag-new">NEW</span>' if p["is_new"] else ""
    swatch = COLOR_HEX.get(p["color"], "#888")
    stock = p["stock"]
    if stock <= 0:
        stock_html = '<div class="pstock out">Out of stock</div>'
    elif stock <= 7:
        stock_html = f'<div class="pstock low">Only {stock} left</div>'
    else:
        stock_html = '<div class="pstock">In stock</div>'
    sizes = core.sizes_of(p)
    old = f"<s>{inr(p['old_price'])}</s>" if p["old_price"] > p["price"] else ""

    return f"""
    <div class="pcard">
        <div class="pstage">
            {new}{sale}
            <span class="tag-color"><i style="background:{swatch}"></i>{esc(p['color'])}</span>
            {photo(p['product_id'], p['name'])}
        </div>
        <div class="pinfo">
            <div class="pcat">{esc(p['category'])} · {esc(p['gender'])}</div>
            <div class="pname">{esc(p['name'])}</div>
            <div class="pdesc">{esc(p['description'])}</div>
            <div class="pprice">{inr(p['price'])}{old}</div>
            <div class="prate">★ {p['rating']} <span>({p['reviews']:,} reviews)</span></div>
            <div class="psizes">Sizes: UK {esc(sizes[0])}–{esc(sizes[-1])}</div>
            {stock_html}
        </div>
    </div>
    """


def render_grid(items, prefix, per_row=4):
    items = list(items)
    with st.container(key=ukey(f"grid_{prefix}")):
        for start in range(0, len(items), per_row):
            row = items[start:start + per_row]
            cols = st.columns(per_row)
            for col, p in zip(cols, row):
                pid = p["product_id"]
                with col:
                    st.html(product_card_html(p))
                    b1, b2 = st.columns([1, 2])
                    with b1:
                        saved = pid in st.session_state.wishlist
                        st.button("♥" if saved else "♡", key=ukey(f"{prefix}_wish_{pid}"), on_click=toggle_wishlist,
                                  args=(pid,), help="Remove from wishlist" if saved else "Save to wishlist")
                    with b2:
                        st.button("Add to Cart →" if p["stock"] > 0 else "Sold out", key=ukey(f"{prefix}_cart_{pid}"),
                                  type="primary", on_click=add_to_cart, args=(pid,), disabled=p["stock"] <= 0)
                    st.button("View details", key=ukey(f"{prefix}_det_{pid}"), on_click=open_product, args=(pid,),
                              help=f"Overview, sizes and buying guide for the {p['name']}")


def section_title(number, title):
    st.html(f'<div class="section-title"><small>{number}</small><h2>{esc(title)}</h2></div>')


def page_head(title, small="", sub=""):
    st.html(f'<div class="page-head"><h1>{esc(title)}</h1><small>{esc(small)}</small></div>'
            + (f'<div class="page-sub">{esc(sub)}</div>' if sub else ""))


def empty_state(icon, title, text):
    st.html(f'<div class="empty-state"><div class="big">{icon}</div><h3>{esc(title)}</h3><p>{esc(text)}</p></div>')


# ============================================================
# HOME
# ============================================================

def render_hero():
    slides_html = ""
    for i, p in enumerate(HERO_ITEMS):
        slides_html += (
            f'<div class="slide" style="--d:{i * SLIDE_SECONDS:.2f}s">'
            f'<div class="shadow"></div>'
            f'{photo(p["product_id"], p["name"])}'
            f'<div class="cap"><span>{esc(p["category"])}</span><b>{esc(p["name"])}</b></div>'
            f'</div>'
        )

    hero_style = ""
    if HERO_BACKGROUND_URL:
        hero_style = (
            'style="background-image: linear-gradient(120deg, rgba(8,12,20,0.92), rgba(10,16,32,0.78)), '
            f"url('{esc(HERO_BACKGROUND_URL)}');\""
        )

    st.html(f"""
<div class="hero" {hero_style}>

    <div class="hero-content">

        <div class="hero-label">NEW SEASON DROP</div>

        <div class="hero-title">
            Find your<br>
            <em>next move.</em>
        </div>

        <div class="hero-description">
            Iconic runners, streetwear legends and court classics, now with a full women's range.
            Pick your pair, or let our AI shopper find it for you.
        </div>

        <div class="hero-stats">
            <div>{len(PRODUCTS)}<small>Iconic models</small></div>
            <div>30<small>Day returns</small></div>
            <div>AI<small>Personal shopper</small></div>
        </div>

    </div>

    <div class="stage">
        {slides_html}
    </div>

</div>
""")

    with st.container(key="hero_cta"):
        b1, b2, b3, b4, _ = st.columns([1, 1, 1, 1, 2])
        with b1:
            st.button("Shop Men", key="hero_men", type="primary", on_click=go, args=("browse", "men"))
        with b2:
            st.button("Shop Women", key="hero_women", on_click=go, args=("browse", "women"))
        with b3:
            st.button("New Arrivals", key="hero_new", on_click=go, args=("browse", "new"))
        with b4:
            st.button("Sale", key="hero_sale", on_click=go, args=("browse", "sale"))


def render_marquee():
    names = "".join(f"<span>{esc(p['name'].replace('Nike ', ''))}</span>" for p in PRODUCTS)
    st.html(f'<div class="marquee"><div class="marquee-track">{names}{names}</div></div>')


def render_benefits():
    st.markdown("<div style='height:25px'></div>", unsafe_allow_html=True)
    benefits = [
        ("🚚", "Free Delivery", "On orders above ₹5,000"),
        ("↩️", "30-Day Returns", "Easy and hassle-free"),
        ("🎓", "Demo Checkout", "Practice orders, no real payments"),
        ("🤖", "AI Shopping", "Personalized recommendations"),
    ]
    for col, (icon, title, text) in zip(st.columns(4), benefits):
        with col:
            st.html(f"""
            <div class="benefit">
                <div class="benefit-icon">{icon}</div>
                <div class="benefit-title">{title}</div>
                <div class="benefit-text">{text}</div>
            </div>
            """)


def page_home():
    render_hero()
    render_marquee()
    render_benefits()

    section_title("01", "Trending Now")
    render_grid(sorted(PRODUCTS, key=lambda p: p["reviews"], reverse=True)[:4], "trend")

    section_title("02", "Women's Collection")
    womens = sorted((p for p in PRODUCTS if p["gender"] == "Women"), key=lambda p: (p["rating"], p["reviews"]), reverse=True)
    render_grid(womens[:4], "wom")
    st.button("View all women's shoes →", key="home_all_women", on_click=go, args=("browse", "women"))

    section_title("03", "The Collection")
    categories = sorted({p["category"] for p in PRODUCTS})
    tab_names = ["All", "Women"] + categories
    for tab, name in zip(st.tabs(tab_names), tab_names):
        with tab:
            if name == "All":
                items = PRODUCTS
            elif name == "Women":
                items = [p for p in PRODUCTS if p["gender"] in ("Women", "Unisex")]
            else:
                items = [p for p in PRODUCTS if p["category"] == name]
            st.markdown("<div style='height:10px'></div>", unsafe_allow_html=True)
            render_grid(items, f"col_{name.lower()}")

    render_ai()


# ============================================================
# BROWSE (Men / Women / Running / ... / Sale / New Arrivals)
# ============================================================

BROWSE_SUB = {
    "new": "Our newest drop: the new women's range.",
    "men": "Men's and unisex shoes.",
    "women": "Women's and unisex shoes.",
    "running": "Road runners and everyday trainers.",
    "lifestyle": "Streetwear icons and everyday sneakers.",
    "basketball": "Court heritage, ready for the street.",
    "training": "Gym and cross-training shoes.",
    "sale": f"Shoes with {core.SALE_MIN_DISCOUNT:.0f}% off or more.",
    "all": "Every shoe in the catalogue.",
}


def page_browse():
    key = st.session_state.filter_key
    if key not in core.NAV_FILTERS:
        key = "all"
    items = core.filter_catalog(key)
    page_head(core.NAV_FILTERS[key], f"{len(items)} SHOES", BROWSE_SUB.get(key, ""))

    c1, c2 = st.columns([3, 1])
    with c2:
        st.selectbox("Sort by", core.SORT_OPTIONS, key="sort_by")
    items = core.sort_products(items, st.session_state.get("sort_by", "Featured"))

    if items.empty:
        empty_state("👟", "Nothing here yet", "No shoes match this section right now.")
    else:
        render_grid(items.to_dict("records"), f"browse_{key}")


# ============================================================
# SEARCH
# ============================================================

def page_search():
    query = st.session_state.search_q.strip()
    page_head("Search", "FIND YOUR PAIR", "Search by name, category, gender, colour or keyword.")

    with st.container(key="suggest"):
        st.caption("Popular searches")
        cols = st.columns(len(core.POPULAR_SEARCHES))
        for col, text in zip(cols, core.POPULAR_SEARCHES):
            with col:
                st.button(text, key=f"sg_{text}", on_click=set_search, args=(text,))

    if not query:
        empty_state("🔍", "What are you looking for?",
                    "Type in the search bar above, or tap a popular search. Try “Women's running shoes”.")
        return

    results = core.search_catalog(query)
    c1, c2 = st.columns([4, 1])
    with c1:
        st.html(f'<div class="page-sub">{len(results)} result{"s" if len(results) != 1 else ""} for '
                f'<b style="color:#fff">“{esc(query)}”</b></div>')
    with c2:
        st.button("✕ Clear search", key="clear_search", on_click=clear_search)

    if results.empty:
        empty_state("😕", "No shoes found",
                    f"We couldn't find anything for “{query}”. Check the spelling, or try a broader search such as "
                    "“running”, “women” or “white”.")
        st.button("Browse all shoes", key="search_browse_all", type="primary", on_click=go, args=("browse", "all"))
    else:
        render_grid(results.to_dict("records"), "search")


# ============================================================
# WISHLIST
# ============================================================

def page_wishlist():
    # drop anything that is not a real product
    st.session_state.wishlist[:] = [p for p in dict.fromkeys(st.session_state.wishlist) if core.get_product(p)]
    wl = [BY_ID[pid] for pid in st.session_state.wishlist]

    page_head("Wishlist", f"{len(wl)} SAVED", "Shoes you love. Pick a size and move them to your cart.")

    if not wl:
        empty_state("♡", "Your wishlist is empty", "Tap the ♡ on any shoe to save it here for later.")
        st.button("Start shopping →", key="wl_shop", type="primary", on_click=go, args=("browse", "all"))
        return

    for p in wl:
        pid = p["product_id"]
        sizes = core.sizes_of(p)
        old = f"<s>{inr(p['old_price'])}</s>" if p["old_price"] > p["price"] else ""
        with st.container(key=f"wlrow_{pid}"):
            c_img, c_info, c_size, c_move, c_rm = st.columns([1.3, 3.2, 1.3, 1.6, 1.3])
            with c_img:
                st.html(f'<div class="thumb">{photo(pid, p["name"])}</div>')
            with c_info:
                st.html(f"""
                    <div class="item-name">{esc(p['name'])}</div>
                    <div class="item-meta">{esc(p['category'])} · {esc(p['gender'])} · {esc(p['color'])}</div>
                    <div class="item-price">{inr(p['price'])}{old}</div>
                    <div class="prate">★ {p['rating']} <span>({p['reviews']:,} reviews)</span></div>
                    <div class="item-meta">Available sizes: UK {', '.join(esc(s) for s in sizes)}</div>
                """)
            with c_size:
                st.selectbox("Size", sizes, index=sizes.index(core.default_size(p)), key=f"wl_size_{pid}",
                             format_func=lambda s: f"UK {s}")
            with c_move:
                st.button("Move to Cart", key=f"wl_move_{pid}", type="primary", on_click=move_to_cart, args=(pid,),
                          disabled=p["stock"] <= 0)
            with c_rm:
                st.button("Remove", key=f"wl_rm_{pid}", on_click=toggle_wishlist, args=(pid,))
                st.button("Details", key=f"wl_det_{pid}", on_click=open_product, args=(pid,))

    st.button("Clear wishlist", key="wl_clear", on_click=clear_wishlist)


# ============================================================
# CART
# ============================================================

def summary_html(totals, with_title=True):
    ship = "FREE" if totals["shipping"] == 0 else inr(totals["shipping"])
    tax_label = f"GST ({core.GST_RATE:.0%}) {'included' if totals['tax_included'] else ''}".strip()
    gap = totals["free_shipping_gap"]
    if totals["subtotal"] and gap:
        pct = min(100, round(100 * totals["subtotal"] / core.FREE_SHIPPING_THRESHOLD))
        note = (f'<div class="free-ship">Add {inr(gap)} more for FREE shipping'
                f'<div class="ship-bar"><i style="width:{pct}%"></i></div></div>')
    elif totals["subtotal"]:
        note = '<div class="free-ship">🎉 You get FREE shipping on this order</div>'
    else:
        note = ""
    return f"""
        {'<div class="sum-title">Order Summary</div>' if with_title else ''}
        <div class="sum-line"><span>Subtotal ({totals['items']} item{'s' if totals['items'] != 1 else ''})</span><span>{inr(totals['subtotal'])}</span></div>
        <div class="sum-line"><span>Shipping</span><span>{ship}</span></div>
        <div class="sum-line"><span>{tax_label}</span><span>{inr(totals['tax'])}</span></div>
        <div class="sum-line total"><span>Total</span><em>{inr(totals['total'])}</em></div>
        {note}
    """


def page_cart():
    lines = core.cart_lines(st.session_state.cart)
    # forget lines whose product vanished
    valid = {(l["pid"], l["size"]) for l in lines}
    st.session_state.cart[:] = [l for l in st.session_state.cart if (l["pid"], l["size"]) in valid]

    totals = core.order_totals(st.session_state.cart)
    page_head("Your Cart", f"{totals['items']} ITEM{'S' if totals['items'] != 1 else ''} · {totals['products']} PRODUCT{'S' if totals['products'] != 1 else ''}")

    if not lines:
        empty_state("🛒", "Your cart is empty", "Add a pair you love and it will show up here.")
        c1, c2, _ = st.columns([1.3, 1.3, 3])
        with c1:
            st.button("Shop all shoes →", key="cart_shop", type="primary", on_click=go, args=("browse", "all"))
        with c2:
            st.button("View wishlist", key="cart_to_wish", on_click=go, args=("wishlist",))
        return

    for l in lines:
        p, size, qty = l["product"], l["size"], l["qty"]
        pid = p["product_id"]
        sizes = core.sizes_of(p)
        at_max = core.cart_qty_for(st.session_state.cart, pid) >= p["stock"]
        size_key = f"cart_size_{pid}_{size}"
        old = f"<s>{inr(p['old_price'])}</s>" if p["old_price"] > p["price"] else ""
        with st.container(key=f"cartrow_{pid}_{size}"):
            c_img, c_info, c_size, c_qty, c_total, c_rm = st.columns([1.3, 3, 1.3, 1.9, 1.3, 1.1])
            with c_img:
                st.html(f'<div class="thumb">{photo(pid, p["name"])}</div>')
            with c_info:
                note = '<div class="stock-note">Maximum available quantity reached</div>' if at_max else (
                    f'<div class="stock-note">Only {p["stock"]} left</div>' if p["stock"] <= 7 else "")
                st.html(f"""
                    <div class="item-name">{esc(p['name'])}</div>
                    <div class="item-meta">{esc(p['category'])} · {esc(p['gender'])} · {esc(p['color'])}</div>
                    <div class="item-price">{inr(p['price'])}{old}</div>{note}
                """)
            with c_size:
                st.selectbox("Size", sizes, index=sizes.index(size) if size in sizes else 0, key=size_key, format_func=lambda s: f"UK {s}",
                             on_change=cart_size_changed, args=(pid, size, size_key))
            with c_qty:
                st.caption("Quantity")
                q1, q2, q3 = st.columns([1, 1, 1])
                with q1:
                    st.button("−", key=f"qty_minus_{pid}_{size}", on_click=cart_qty_change, args=(pid, size, -1),
                              help="Decrease quantity")
                with q2:
                    st.html(f'<div class="qty-box">{qty}</div>')
                with q3:
                    st.button("+", key=f"qty_plus_{pid}_{size}", on_click=cart_qty_change, args=(pid, size, 1),
                              disabled=at_max, help="Maximum stock reached" if at_max else "Increase quantity")
            with c_total:
                st.html(f'<div class="item-price">{inr(l["line_total"])}</div><div class="item-meta">{qty} × {inr(p["price"])}</div>')
            with c_rm:
                st.button("Remove", key=f"cart_rm_{pid}_{size}", on_click=cart_remove, args=(pid, size))
                st.button("Details", key=f"cart_det_{pid}_{size}", on_click=open_product, args=(pid, ))

    left, right = st.columns([1.6, 1])
    with left:
        b1, b2, _ = st.columns([1.2, 1, 1])
        with b1:
            st.button("← Continue shopping", key="cart_continue", on_click=go, args=("browse", "all"))
        with b2:
            st.button("Clear Cart", key="cart_clear", on_click=clear_cart)
    with right:
        with st.container(key="summary"):
            st.html(summary_html(totals))
            st.button("Proceed to Checkout →", key="cart_checkout", type="primary", on_click=go, args=("checkout",))


# ============================================================
# CHECKOUT  (demo only: no real payment, no card / CVV / UPI data collected)
# ============================================================

def order_lines_html(items):
    """items: list of dicts with pid, name, size, qty, price, line_total"""
    out = ""
    for it in items:
        out += f"""
        <div class="order-line">
            <div class="thumb">{photo(it['pid'], it['name'])}</div>
            <div class="grow">
                <div class="item-name">{esc(it['name'])}</div>
                <div class="item-meta">Size UK {esc(it['size'])} · Qty {it['qty']} · {inr(it['price'])} each</div>
            </div>
            <div class="amt">{inr(it['line_total'])}</div>
        </div>"""
    return out


def page_checkout():
    cart = st.session_state.cart
    page_head("Checkout", "DEMO STORE", "Review your order, enter delivery details and place a practice order.")

    if not cart:
        empty_state("🛒", "Nothing to check out", "Your cart is empty. Add a pair first.")
        st.button("Shop all shoes →", key="co_shop", type="primary", on_click=go, args=("browse", "all"))
        return

    lines = core.cart_lines(cart)
    items = [{"pid": l["pid"], "name": l["product"]["name"], "size": l["size"], "qty": l["qty"],
              "price": l["product"]["price"], "line_total": l["line_total"]} for l in lines]
    totals = core.order_totals(cart)

    # ---- A. order summary
    st.html('<div class="step-title"><b>A</b>Order summary</div>')
    with st.container(key="order_summary"):
        st.html(order_lines_html(items) + summary_html(totals, with_title=False))
    st.button("← Edit cart", key="co_edit_cart", on_click=go, args=("cart",))

    errors = st.session_state.checkout_errors
    with st.form("checkout_form", border=False):
        # ---- B. customer information
        st.html('<div class="step-title"><b>B</b>Customer information</div>')
        st.text_input("Full name", key="co_name", placeholder="e.g. Ananya Rao")
        c1, c2 = st.columns(2)
        with c1:
            st.text_input("Email address", key="co_email", placeholder="you@example.com")
        with c2:
            st.text_input("Mobile number", key="co_phone", placeholder="10-digit mobile number", max_chars=14)

        # ---- C. shipping address
        st.html('<div class="step-title"><b>C</b>Shipping address</div>')
        c1, c2 = st.columns([1, 2])
        with c1:
            st.text_input("House / Flat number", key="co_house")
        with c2:
            st.text_input("Street address", key="co_street")
        c1, c2 = st.columns(2)
        with c1:
            st.text_input("City", key="co_city")
        with c2:
            st.selectbox("State", core.INDIAN_STATES, index=None, placeholder="Select your state", key="co_state")
        c1, c2 = st.columns(2)
        with c1:
            st.text_input("PIN code", key="co_pin", max_chars=6, placeholder="6 digits")
        with c2:
            st.selectbox("Country", ["India"], key="co_country")

        # ---- D. payment method (demo)
        st.html('<div class="step-title"><b>D</b>Payment method</div>')
        st.radio("Payment method", list(core.PAYMENT_METHODS), format_func=core.PAYMENT_METHODS.get, key="co_payment",
                 label_visibility="collapsed")
        st.html('<div class="demo-note">🎓 <b>Demo checkout.</b> No payment is processed and no card number, CVV or UPI '
                'ID is asked for, collected or stored. Choosing UPI or Card only records the method name on your demo order.</div>')

        # ---- E. place order
        st.html('<div class="step-title"><b>E</b>Place order</div>')
        if errors:
            lis = "".join(f"<li>{esc(m)}</li>" for m in errors.values())
            st.html(f'<div class="form-error"><b>Please fix the following:</b><ul>{lis}</ul></div>')
        st.form_submit_button(f"Place Order · {inr(totals['total'])}", type="primary", on_click=place_order)


# ============================================================
# ORDER CONFIRMATION
# ============================================================

def page_confirmation():
    order = st.session_state.last_order
    if not order:
        empty_state("📦", "No recent order", "Place an order from your cart to see its confirmation here.")
        st.button("Shop all shoes →", key="conf_none", type="primary", on_click=go, args=("browse", "all"))
        return

    t, a, c = order["totals"], order["address"], order["customer"]
    st.html(f"""
    <div class="order-hero">
        <div class="tick">✓</div>
        <h1>Order confirmed</h1>
        <div style="color:#C3CCD8">Thank you, {esc(c['name'].split()[0])}! This is a <b>demo order</b>: no payment was taken and nothing will be shipped.</div>
        <div class="order-id">{esc(order['order_id'])}</div>
        <div style="color:#93A0B1;font-size:13px;margin-top:10px">Placed on {esc(order['placed_at'])}</div>
    </div>
    """)

    st.html('<div class="step-title"><b>✓</b>What you ordered</div>')
    with st.container(key="order_summary"):
        st.html(order_lines_html(order["items"]) + summary_html(t, with_title=False))

    c1, c2, c3 = st.columns(3)
    with c1:
        st.html(f'<div class="info-card"><h4>Deliver to</h4><p><b style="color:#fff">{esc(c["name"])}</b><br>'
                f'{esc(a["house"])}, {esc(a["street"])}<br>{esc(a["city"])}, {esc(a["state"])} {esc(a["pin"])}<br>{esc(a["country"])}</p></div>')
    with c2:
        st.html(f'<div class="info-card"><h4>Contact</h4><p>{esc(c["email"])}<br>+91 {esc(c["phone"])}</p></div>')
    with c3:
        st.html(f'<div class="info-card"><h4>Payment</h4><p>{esc(order["payment"])}<br>'
                f'<span style="color:#FFC9AE">Demo only. No payment processed.</span></p></div>')

    st.markdown("<div style='height:12px'></div>", unsafe_allow_html=True)
    st.button("Continue shopping →", key="conf_continue", type="primary", on_click=go, args=("home",))


# ============================================================
# PRODUCT OVERVIEW PAGE  (helps the buyer decide: what it is, who it suits, what to keep in mind, sizes, delivery)
# ============================================================

def _ul(items):
    return "".join(f"<li>{esc(i)}</li>" for i in items)


def page_product():
    pid = st.session_state.detail_pid
    p = BY_ID.get(pid) if pid else None
    st.button("← Back", key="pd_back", on_click=back_from_product)
    if p is None:
        empty_state("👟", "Shoe not found", "That product is not in the catalogue. Browse all shoes to pick a pair.")
        st.button("Browse all shoes", key="pd_none_browse", type="primary", on_click=go, args=("browse", "all"))
        return

    ov = core.product_overview(p)
    facts = core.price_facts(p)
    level, stock_text = core.stock_message(p)
    sizes = core.sizes_of(p)
    out_of_stock = level == "out"

    # ------------------------------------------------------------------ top: photo + buy box
    left, right = st.columns([1.15, 1], gap="large")
    with left:
        tag_new = '<span class="tag-new">NEW</span>' if p["is_new"] else ""
        tag_sale = f'<span class="tag-sale">-{round(p["discount"])}%</span>' if p["discount"] > 0 else ""
        st.html(f'<div class="pd-stage">{tag_new}{tag_sale}{photo(pid, p["name"])}</div>')
    with right:
        save = (f'<span class="pd-save">You save {inr(facts["save"])}</span>' if facts["save"] > 0 else "")
        old = f"<s>{inr(facts['mrp'])}</s>" if facts["save"] > 0 else ""
        st.html(f"""
            <div class="pd-crumb">{esc(p['category'])} · {esc(p['gender'])} · {esc(ov['type'])}</div>
            <h1 class="pd-title">{esc(p['name'])}</h1>
            <div class="pd-tagline">{esc(ov['tagline'])}</div>
            <div class="pd-rate">★ {p['rating']} <span>({p['reviews']:,} reviews · sample rating)</span></div>
            <div class="pd-price">{inr(p['price'])}{old}{save}</div>
            <div class="pd-note">{esc(facts['tax'])} · {esc(facts['shipping'])}</div>
            <div class="pd-chip {level}">{esc(stock_text)}</div>
        """)
        st.selectbox("Select size (UK)", sizes, index=sizes.index(core.default_size(p)), key=f"pd_size_{pid}",
                     format_func=lambda s: f"UK {s}", disabled=out_of_stock)
        b1, b2, b3 = st.columns([1.5, 1.2, 0.7])
        with b1:
            st.button("Add to Cart →" if not out_of_stock else "Sold out", key=f"pd_add_{pid}", type="primary",
                      on_click=add_selected_size, args=(pid,), disabled=out_of_stock)
        with b2:
            st.button("Buy now", key=f"pd_buy_{pid}", on_click=add_selected_size, args=(pid, True), disabled=out_of_stock)
        with b3:
            saved = pid in st.session_state.wishlist
            st.button("♥" if saved else "♡", key=f"pd_wish_{pid}", on_click=toggle_wishlist, args=(pid,),
                      help="Remove from wishlist" if saved else "Save to wishlist")
        st.html(f"""
            <div class="pd-perks">
                <div class="pd-perk"><i>🚚</i><div>{esc(facts['shipping'])}.</div></div>
                <div class="pd-perk"><i>↩️</i><div>Easy 30-day returns (store policy of this demo shop).</div></div>
                <div class="pd-perk"><i>🎓</i><div>Demo checkout: no real payment is taken.</div></div>
            </div>
        """)
        st.button("🤖 Ask the AI shopper about this shoe", key=f"pd_ai_{pid}", on_click=ask_ai_about, args=(pid,))

    # ------------------------------------------------------------------ overview + highlights
    hl = "".join(f'<div class="pd-card"><b>{esc(t)}</b><span>{esc(d)}</span></div>' for t, d in ov["highlights"])
    st.html(f"""
        <div class="pd-section">
            <h2><small>01</small>Overview</h2>
            <div class="pd-lead">{esc(ov['overview'])}</div>
            <div class="pd-catalogue">From the catalogue: “{esc(p['description'])}”</div>
            <div class="pd-grid">{hl}</div>
        </div>
    """)

    # ------------------------------------------------------------------ is it right for me?
    wear = (f'<div class="pd-card" style="margin-top:14px"><b>How to wear it</b><span>{esc(ov["wear_with"])}</span></div>'
            if ov["wear_with"] else "")
    st.html(f"""
        <div class="pd-section">
            <h2><small>02</small>Is it right for you?</h2>
            <div class="pd-two">
                <div class="pd-box good"><h4>Great if you…</h4><ul>{_ul(ov['great_if'])}</ul></div>
                <div class="pd-box care"><h4>Good to know before you buy</h4><ul>{_ul(ov['keep'])}</ul></div>
            </div>
            {wear}
        </div>
    """)

    # ------------------------------------------------------------------ facts
    feature_list = ", ".join(f.strip() for f in str(p["features"]).split(",") if f.strip())
    rows = [("Model", p["name"]), ("Type", ov["type"]), ("Category", p["category"]), ("Listed for", p["gender"]),
            ("Colour", p["color"]), ("Best for", p["use_case"]), ("Key features", feature_list),
            ("Price", f"{inr(facts['price'])}" + (f" (MRP {inr(facts['mrp'])})" if facts["save"] > 0 else "")),
            ("Customer rating", f"★ {p['rating']} from {p['reviews']:,} reviews (sample data)"),
            ("Product code", p["product_id"])]
    fact_html = "".join(f'<div class="pd-fact"><span>{esc(k)}</span><b>{esc(v)}</b></div>' for k, v in rows)
    st.html(f'<div class="pd-section"><h2><small>03</small>Product facts</h2><div class="pd-facts">{fact_html}</div></div>')

    # ------------------------------------------------------------------ sizes and stock
    chips = "".join(f"<span>UK {esc(s)}</span>" for s in sizes)
    st.html(f"""
        <div class="pd-section">
            <h2><small>04</small>Sizes &amp; availability</h2>
            <div class="pd-sizes">{chips}</div>
            <div class="pd-chip {level}">{esc(stock_text)}</div>
            <div class="pd-note" style="margin-top:12px;max-width:760px">{esc(core.SIZE_TIP)} Stock numbers are sample data in this demo store.</div>
        </div>
    """)

    # ------------------------------------------------------------------ same model, other listing
    others = core.other_versions(pid)
    if others:
        st.html('<div class="pd-section"><h2><small>05</small>Also available as</h2></div>')
        for o in others:
            c1, c2 = st.columns([3, 1])
            with c1:
                st.html(f'<div class="pd-lead" style="margin:4px 0">The {esc(o["name"])} is also listed for '
                        f'<b style="color:#fff">{esc(o["gender"])}</b> at {inr(o["price"])} ({esc(o["color"])}).</div>')
            with c2:
                st.button(f"View {o['gender']}'s version", key=f"pd_other_{o['product_id']}", on_click=open_product, args=(o["product_id"],))

    # ------------------------------------------------------------------ similar shoes
    st.html(f'<div class="pd-section"><h2><small>{"06" if others else "05"}</small>You may also like</h2></div>')
    render_grid(core.similar_products(pid, 4), f"sim_{pid}")


# ============================================================
# AI SHOPPING SECTION + CHAT
# ============================================================

def render_ai():
    st.html(f"""
<div class="ai-section">

    <div class="ai-label">{BRAND} INTELLIGENCE</div>

    <div class="ai-title">Meet your personal<br>AI shopper.</div>

    <div class="ai-description">
        Tell us what you're looking for. Our AI agent searches the catalogue,
        compares options, checks your size and recommends the right pair,
        using real product data, never guesses.
    </div>

    <div class="ai-chips">
        <span>🔎 Search products</span>
        <span>📋 Product details</span>
        <span>📦 Size &amp; stock check</span>
        <span>⭐ Smart recommendations</span>
    </div>

</div>
""")

    st.markdown("### Try asking")

    q1, q2, q3, q4 = st.columns(4)
    with q1:
        st.button("🏃 Best running shoes under ₹15,000", key="q1", on_click=set_prompt,
                  args=("Find me the best running shoes under ₹15000.",))
    with q2:
        st.button("👟 Retro sneakers in size 9", key="q2", on_click=set_prompt,
                  args=("Show me retro lifestyle sneakers available in size 9.",))
    with q3:
        st.button("🏀 Basketball-style shoes for men", key="q3", on_click=set_prompt,
                  args=("Recommend basketball-style shoes for men.",))
    with q4:
        st.button("👩 Women's running shoes", key="q4", on_click=set_prompt,
                  args=("Show me women's running shoes and tell me which sizes are available.",))

    for message in st.session_state.messages:
        with st.chat_message(message["role"]):
            st.markdown(message["content"])
            if message.get("trace"):
                with st.expander("🔧 Agent Tool Activity"):
                    for step in message["trace"]:
                        st.write(f"**Tool:** {step['tool']}")
                        st.json(step["arguments"])

    user_input = st.chat_input("Ask your AI shopping assistant...")

    if st.session_state.get("pending_prompt"):
        user_input = st.session_state.pop("pending_prompt")

    if user_input:
        history = [{"role": m["role"], "content": m["content"]} for m in st.session_state.messages]

        st.session_state.messages.append({"role": "user", "content": user_input})

        with st.chat_message("user"):
            st.markdown(user_input)

        with st.chat_message("assistant"):
            with st.spinner("AI shopper is searching..."):
                answer, trace = core.run_agent(user_input, history)

            st.markdown(answer)

            if trace:
                with st.expander("🔧 Agent Tool Activity"):
                    for step in trace:
                        st.write(f"**Tool:** {step['tool']}")
                        st.json(step["arguments"])

        st.session_state.messages.append({
            "role": "assistant",
            "content": answer,
            "trace": [{"tool": s["tool"], "arguments": s["arguments"]} for s in trace],
        })

    if st.session_state.messages:
        st.button("Clear conversation", key="clear_chat", on_click=clear_chat)


def page_ai():
    page_head("AI Shopper", "POWERED BY GROQ", "Ask for a recommendation, check a size, compare shoes.")
    render_ai()


# ============================================================
# FOOTER
# ============================================================

def render_footer():
    st.html(f"""
<div class="footer">

    <div class="footer-logo">NIKE<span>E</span></div>

    <br>

    <div class="footer-text">

        Performance. Style. Intelligence.

        <br><br>

        © 2026 {BRAND}. Educational AI project. Not affiliated with or endorsed by Nike, Inc.
        Product names and photos belong to their respective owners.
        Prices, ratings and stock levels are sample data. Checkout is a demo: no real payments are processed.

    </div>

</div>
""")


# ============================================================
# ROUTER
# ============================================================

PAGES = {
    "home": page_home,
    "browse": page_browse,
    "search": page_search,
    "product": page_product,
    "wishlist": page_wishlist,
    "cart": page_cart,
    "checkout": page_checkout,
    "confirmation": page_confirmation,
    "ai": page_ai,
}

render_topbar()
render_navbar()

PAGES.get(st.session_state.page, page_home)()

render_footer()

def scroll_to_top():
    """Start a newly opened page at the top. Uses st.html(unsafe_allow_javascript=True) on current Streamlit and
    falls back to the older components API; if neither exists the page simply keeps its scroll position."""
    js = """<script>(document.querySelector('[data-testid="stMain"]') || document.documentElement).scrollTo(0, 0); window.scrollTo(0, 0);</script>"""
    try:
        st.html(js, unsafe_allow_javascript=True)
        return
    except TypeError:                                     # older Streamlit: st.html has no unsafe_allow_javascript
        pass
    except Exception:
        return
    try:
        import streamlit.components.v1 as components
        components.html(js.replace("document.querySelector", "window.parent.document.querySelector")
                          .replace("document.documentElement", "window.parent.document.documentElement"), height=0)
    except Exception:
        pass


if st.session_state.pop("scroll_top", False):             # new page: start at the top instead of the old scroll position
    scroll_to_top()