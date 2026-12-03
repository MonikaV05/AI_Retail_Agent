"""
NIKEE image pipeline.

For every product it:
  1. looks for a photo YOU placed by hand in nikee_assets/manual/<ID>.jpg|png|webp (always wins),
     then tries links in this order: IMAGE_OVERRIDES -> official Nike-hosted `image` -> og:image of the official
     product `page` -> any other `image` link -> the same links through two public image proxies (last resort),
  2. downloads it ONCE (a manifest remembers the link, so re-running skips finished photos),
  3. REJECTS photos that cannot be trusted: tiny images, generic site banners (nike.in home page) and a photo that is
     byte-identical to another product's photo (so one shoe can never silently show another shoe's picture),
  4. removes a flat grey studio background, trims empty space and centres the shoe on a fixed 800x600 canvas,
  5. saves a small WebP (atomically) in the asset directory and detects the shoe's main colour.

If a photo cannot be fetched the website shows a branded placeholder instead, so a broken-image icon never appears.
"""

import io
import re
import json
import hashlib
import html as html_lib
import os
import time
from pathlib import Path
from urllib.parse import urlparse, quote

import requests
from PIL import Image, ImageChops, ImageDraw, UnidentifiedImageError

CANVAS = (800, 600)           # every saved photo has exactly this size -> identical aspect ratio everywhere
WORK_SIDE = 900               # photos are shrunk to this before cleaning (keeps flood-fill fast)
SHOE_FILL = 0.90              # the shoe may fill at most 90% of the canvas width / height
MIN_SIDE = 250                # photos smaller than this (px) are thumbnails/icons, not product photos
RETRY_STATUS = {429, 500, 502, 503, 504}
MANUAL_DIRNAME = "manual"     # drop your own <ID>.jpg / .png / .webp here (e.g. nikee_assets/manual/NK014.jpg)
MANUAL_EXTS = (".webp", ".jpg", ".jpeg", ".png")
# og:image links that are site-wide banners, never a specific shoe
GENERIC_IMAGE_MARKERS = ("seo-title", "/seo/", "og-default", "default-share", "nike-logo", "homepage", "hero-banner")

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36",
    # AVIF is left out on purpose: Pillow cannot always open it and the CDN would otherwise prefer it.
    "Accept": "image/webp,image/png,image/jpeg,image/*;q=0.8,*/*;q=0.5",
    "Accept-Language": "en-IN,en;q=0.9",
}
PAGE_HEADERS = {**HEADERS, "Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.5"}

# Reference colours used to name each shoe's main colour
PALETTE = {
    "Black": (25, 25, 28), "White": (245, 245, 245), "Grey": (135, 135, 140), "Beige": (215, 195, 160),
    "Brown": (115, 80, 50), "Red": (200, 30, 40), "Orange": (240, 120, 30), "Yellow": (240, 210, 40),
    "Green": (40, 150, 70), "Blue": (40, 80, 200), "Purple": (120, 60, 170), "Pink": (240, 130, 170),
}
NEUTRALS = {"Black", "White", "Grey", "Beige"}


# ----------------------------------------------------------------------------- downloading

class ImageFetchError(Exception):
    pass


def _cffi_get(url, timeout):
    """Optional last try with curl_cffi, which imitates a real Chrome browser. None if it is not installed or fails."""
    try:
        from curl_cffi import requests as cffi_requests
        return cffi_requests.get(url, impersonate="chrome", timeout=timeout,
                                 headers={"Accept": HEADERS["Accept"], "Referer": "https://www.nike.com/"})
    except Exception:
        return None


def fetch_bytes(url, session=None, timeout=25, retries=2):
    """
    Download an image URL. Routes, in order: a browser-like request, one with a Nike referer (both retried on
    timeouts / 429 / 5xx), then (only if curl_cffi is installed) a request that imitates a real Chrome browser.
    Raises ImageFetchError with a short reason ("HTTP 403", "no connection (...)", "not an image (...)").
    """
    use_cffi = session is None
    session = session or requests
    last, offline = "no attempt", False
    for headers in (HEADERS, {**HEADERS, "Referer": "https://www.nike.com/"}):
        for attempt in range(retries + 1):
            try:
                r = session.get(url, headers=headers, timeout=timeout)
            except requests.exceptions.ConnectionError as exc:  # no internet / DNS / blocked: retrying will not help
                last, offline = f"no connection ({type(exc).__name__})", True
                break
            except requests.RequestException as exc:           # timeouts and other transient errors: retry
                last = f"timeout or network hiccup ({type(exc).__name__})"
                time.sleep(0.6 * (attempt + 1))
                continue
            ctype = r.headers.get("Content-Type", "image")
            if r.status_code == 200 and r.content and "image" in ctype:
                return r.content
            last = f"HTTP {r.status_code}" if r.status_code != 200 else f"not an image ({ctype.split(';')[0]})"
            if r.status_code in RETRY_STATUS:
                time.sleep(0.6 * (attempt + 1))
                continue
            break                                               # 403 / 404 ...: retrying the same request is pointless
        if offline:
            break
    if use_cffi:                                                # last route: look like a real Chrome browser
        r = _cffi_get(url, timeout)
        if r is not None and r.status_code == 200 and r.content and "image" in str(r.headers.get("Content-Type", "image")):
            return r.content
    raise ImageFetchError(last)


def short_reason(msg):
    """Turn a technical failure message into a short, human sentence."""
    msg = str(msg)
    m = re.search(r"HTTP (\d{3})", msg)
    if m:
        code = int(m.group(1))
        if code in (401, 403, 406, 429):
            return f"blocked by the shop (HTTP {code})"
        if code in (404, 410):
            return f"link no longer exists (HTTP {code})"
        return f"server problem (HTTP {code})"
    if "no connection" in msg or "ConnectionError" in msg:
        return "no connection to the image host"
    if "could not load page" in msg:
        return "the product page could not be loaded"
    if "not an image" in msg:
        return "the link returned a web page, not a photo"
    if "too small" in msg:
        return "only a thumbnail is available"
    if "identical" in msg:
        return "same picture as another shoe, rejected"
    if "generic banner" in msg or "home page" in msg or "no og:image" in msg:
        return "product page has no usable photo"
    if "not a usable image" in msg:
        return "the download was not a usable photo"
    if "timeout" in msg:
        return "the shop was too slow to answer"
    return msg[:70]


def describe_exception(exc):
    """One clean sentence for any exception raised while fetching / processing a photo (never a Python object repr)."""
    if isinstance(exc, UnidentifiedImageError):
        return "not a usable image file"
    if isinstance(exc, (ImageFetchError, ValueError)):
        return str(exc)
    return f"{type(exc).__name__}: {str(exc)[:80]}"


def summarise_errors(errors):
    """['image: HTTP 403', 'proxy: HTTP 404', ...] -> 'blocked by the shop (HTTP 403) / link no longer exists (HTTP 404)'."""
    reasons = []
    for e in errors:
        if ": " not in e:
            continue
        r = short_reason(e.split(": ", 1)[1])
        if r not in reasons:
            reasons.append(r)
    return " / ".join(reasons[:2]) or "no photo link"


def short_note(row):
    """The one-line explanation printed for a product in the report table."""
    if row["status"] == "placeholder":
        return summarise_errors(row["detail"].split("; ")) if row["detail"] else "no image link in the catalogue"
    return row["detail"]


def normalize_page_url(url):
    """nike.com/in/... redirects to nike.in, whose pages carry a generic og:image. The global page of the same
    product (nike.com/t/...) has the real one, so country prefixes are removed."""
    p = urlparse(url)
    if p.netloc.endswith("nike.com"):
        path = re.sub(r"^/[a-z]{2}(?:/[a-z]{2})?/t/", "/t/", p.path)
        return f"https://www.nike.com{path}"
    return url


def is_official_host(url):
    host = urlparse(url).netloc.lower()
    return host.endswith("nike.com") or host.endswith("static.nike.com") or host.endswith("nike.in")


def og_image_from_page(page_url, session=None, timeout=25):
    """Read the product photo link (og:image) from a nike.com product page. Rejects generic site banners."""
    session = session or requests
    page_url = normalize_page_url(page_url)
    try:
        r = session.get(page_url, headers=PAGE_HEADERS, timeout=timeout)
    except requests.RequestException as exc:
        raise ImageFetchError(f"could not load page ({type(exc).__name__})")
    if r.status_code != 200:
        raise ImageFetchError(f"HTTP {r.status_code}")
    final = urlparse(getattr(r, "url", "") or page_url)
    if final.path in ("", "/") and urlparse(page_url).path not in ("", "/"):
        raise ImageFetchError("redirected to the home page (product page not available in this region)")
    for pattern in (r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)',
                    r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']og:image["\']'):
        m = re.search(pattern, r.text, flags=re.I)
        if m:
            link = html_lib.unescape(m.group(1))
            if any(tok in link.lower() for tok in GENERIC_IMAGE_MARKERS):
                raise ImageFetchError("og:image is a generic banner, not the shoe")
            return link
    raise ImageFetchError("no og:image found on the page")


def proxy_url(url):
    """Public image proxy (wsrv.nl). Used only as a last resort when a shop blocks scripted downloads."""
    return "https://wsrv.nl/?w=1200&url=" + quote(str(url), safe="")


def duckduckgo_proxy_url(url):
    """Second public image proxy (DuckDuckGo). Another last-resort route to the same photo."""
    return "https://external-content.duckduckgo.com/iu/?f=1&u=" + quote(str(url), safe="")


def candidate_links(product, overrides=None, proxy=True):
    """Ordered list of (kind, url) photo sources: override -> official image -> official page -> other image links
    -> (last resort) the same image links through the image proxy."""
    overrides = overrides or {}
    out = []
    ov = overrides.get(product["product_id"])
    for link in ([ov] if isinstance(ov, str) else list(ov or [])):
        if link:
            out.append(("override", link))
    extra = [product["image"]] if product.get("image") else []
    extra += list(product.get("images") or [])
    official = [u for u in extra if is_official_host(u)]
    other = [u for u in extra if not is_official_host(u)]
    out += [("image", u) for u in official]
    if product.get("page"):
        out.append(("page", product["page"]))
    out += [("image", u) for u in other]
    if proxy:
        direct = [u for k, u in out if k in ("override", "image")][:2]
        out += [("proxy", proxy_url(u)) for u in direct] + [("proxy", duckduckgo_proxy_url(u)) for u in direct]
    seen, unique = set(), []
    for kind, u in out:
        if u not in seen:
            seen.add(u)
            unique.append((kind, u))
    return unique


def manual_photo(asset_dir, pid):
    """A photo you placed by hand in nikee_assets/manual/ (any of .webp .jpg .jpeg .png), or None."""
    for ext in MANUAL_EXTS:
        f = Path(asset_dir) / MANUAL_DIRNAME / f"{pid}{ext}"
        if f.exists():
            return f
    return None


# ----------------------------------------------------------------------------- cleaning

def _corner_colour(rgb):
    """Background colour if the four corners agree, else None."""
    w, h = rgb.size
    pts = [rgb.getpixel(p) for p in ((0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1))]
    if all(max(abs(a - b) for a, b in zip(pts[0], p)) <= 14 for p in pts[1:]):
        return pts[0]
    return None


def remove_flat_background(img):
    """
    Make a flat, NON-white studio background transparent (flood-filled from the corners, so shoe parts inside
    the outline are safe). White backgrounds are left alone: the page blends them away on its light photo stage.
    """
    rgba = img.convert("RGBA")
    if rgba.getchannel("A").getextrema()[0] < 250:            # already has transparency
        return rgba
    bg = _corner_colour(rgba.convert("RGB"))
    if bg is None or min(bg) >= 238:
        return rgba
    w, h = rgba.size
    for xy in ((0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1)):
        ImageDraw.floodfill(rgba, xy, (0, 0, 0, 0), thresh=36)
    return rgba


def crop_to_shoe(img):
    """Trim empty background so every shoe fills its card the same way."""
    rgba = img.convert("RGBA")
    alpha = rgba.getchannel("A")
    if alpha.getextrema()[0] < 250:                           # transparent PNG / keyed background
        box = alpha.point(lambda v: 255 if v > 16 else 0).getbbox()
    else:                                                     # photo on a white background
        diff = ImageChops.difference(rgba.convert("RGB"), Image.new("RGB", rgba.size, (255, 255, 255))).convert("L")
        box = diff.point(lambda v: 255 if v > 8 else 0).getbbox()
    if not box:
        return rgba
    w, h = rgba.size
    bw, bh = box[2] - box[0], box[3] - box[1]
    if bw < 0.4 * w or bh < 0.25 * h:                         # suspicious crop: keep the full image
        return rgba
    pad = int(0.04 * max(bw, bh))
    box = (max(0, box[0] - pad), max(0, box[1] - pad), min(w, box[2] + pad), min(h, box[3] + pad))
    return rgba.crop(box)


def fit_on_canvas(img, canvas=CANVAS, fill=SHOE_FILL):
    """Centre the shoe on a transparent canvas of fixed size (object-fit: contain)."""
    cw, ch = canvas
    img = img.copy()
    img.thumbnail((int(cw * fill), int(ch * fill)), Image.LANCZOS)
    out = Image.new("RGBA", canvas, (0, 0, 0, 0))
    out.paste(img, ((cw - img.width) // 2, (ch - img.height) // 2), img)
    return out


def detect_color(img):
    """Name the main colour of the shoe (ignores transparent and white background)."""
    raw = img.convert("RGBA").resize((72, 72)).tobytes()
    counts, total = {}, 0
    for i in range(0, len(raw), 4):
        r, g, b, a = raw[i], raw[i + 1], raw[i + 2], raw[i + 3]
        if a < 40 or (r > 240 and g > 240 and b > 240):
            continue
        name = min(PALETTE, key=lambda n: sum((c1 - c2) ** 2 for c1, c2 in zip((r, g, b), PALETTE[n])))
        counts[name] = counts.get(name, 0) + 1
        total += 1
    if total < 0.12 * 72 * 72:                                # almost nothing but background -> white shoe
        return "White"
    chromatic = {n: c for n, c in counts.items() if n not in NEUTRALS and c >= 0.12 * total}
    if chromatic:
        return max(chromatic, key=chromatic.get)
    neutral = {n: c for n, c in counts.items() if n in NEUTRALS}
    return max(neutral, key=neutral.get) if neutral else "Multicolor"


def prepare_image(raw_bytes):
    """bytes -> (800x600 RGBA image ready to save, detected colour)."""
    img = Image.open(io.BytesIO(raw_bytes))
    img.load()
    if min(img.size) < MIN_SIDE:
        raise ValueError(f"image too small ({img.width}x{img.height}px), looks like a thumbnail")
    img.thumbnail((WORK_SIDE, WORK_SIDE), Image.LANCZOS)
    cleaned = crop_to_shoe(remove_flat_background(img))
    colour = detect_color(cleaned)
    return fit_on_canvas(cleaned), colour


# ----------------------------------------------------------------------------- pipeline

def _load_json(path):
    try:
        return json.loads(Path(path).read_text())
    except Exception:
        return {}


def _save_webp(img, target):
    """Write the WebP atomically so a crashed run can never leave a half-written photo behind."""
    tmp = target.with_suffix(".tmp.webp")
    img.save(tmp, "WEBP", quality=82, method=4)
    os.replace(tmp, target)


def run_pipeline(products, asset_dir, overrides=None, force=False, session=None, verbose=True, fetch=None, fetch_page=None):
    """
    Download + optimise every product photo. Returns a list of report rows:
      {"pid", "name", "status", "detail", "color", "source"}   status: ready | cached | placeholder
    `fetch` / `fetch_page` can be replaced in tests so no network is needed.
    """
    asset_dir = Path(asset_dir)
    asset_dir.mkdir(parents=True, exist_ok=True)
    (asset_dir / MANUAL_DIRNAME).mkdir(exist_ok=True)
    fetch = fetch or (lambda url: fetch_bytes(url, session))
    fetch_page = fetch_page or (lambda url: og_image_from_page(url, session))

    manifest_path = asset_dir / "manifest.json"
    colors_path = asset_dir / "colors.json"
    manifest = _load_json(manifest_path)
    colors = _load_json(colors_path)
    memo = {}                                                 # url -> raw bytes: the same link is never downloaded twice per run
    used = {k: v.get("sha1") for k, v in manifest.items() if v.get("sha1")}   # product -> hash of the photo it uses
    report = []

    for p in products:
        pid, target = p["product_id"], asset_dir / f"{p['product_id']}.webp"
        cands = candidate_links(p, overrides)
        row = {"pid": pid, "name": p["name"], "status": "placeholder", "detail": "", "color": colors.get(pid, "-"), "source": ""}

        # ---- 1. a photo you placed by hand always wins
        manual = manual_photo(asset_dir, pid)
        if manual is not None:
            stamp = f"manual:{manual.name}:{manual.stat().st_mtime_ns}"
            known = manifest.get(pid, {})
            if not force and target.exists() and known.get("source") == stamp:
                row.update(status="cached", detail="your own photo (manual folder)", color=colors.get(pid, "-"), source=stamp)
                report.append(row)
                continue
            try:
                raw = manual.read_bytes()
                img, colour = prepare_image(raw)
                _save_webp(img, target)
                manifest[pid] = {"source": stamp, "resolved": str(manual), "file": target.name, "size": list(CANVAS),
                                 "bytes": target.stat().st_size, "color": colour, "sha1": hashlib.sha1(raw).hexdigest(),
                                 "saved_at": time.strftime("%Y-%m-%d %H:%M:%S")}
                colors[pid] = colour
                used[pid] = manifest[pid]["sha1"]
                row.update(status="ready", color=colour, source=stamp, detail="your own photo (manual folder)")
                report.append(row)
                continue
            except Exception as exc:
                row["detail"] = f"manual photo unusable ({exc}); trying the links. "

        # ---- 2. cache: same link as last time and the file is still there -> nothing to do
        known = manifest.get(pid, {})
        if not force and target.exists() and known.get("source") in {u for _, u in cands}:
            row.update(status="cached", detail="already downloaded", color=colors.get(pid, known.get("color", "-")),
                       source=known.get("source", ""))
            report.append(row)
            continue

        # ---- 3. download
        errors = []
        for kind, link in cands:
            url = link
            try:
                if kind == "page":
                    url = fetch_page(link)
                raw = memo.get(url) or fetch(url)
                memo[url] = raw
                digest = hashlib.sha1(raw).hexdigest()
                clash = next((other for other, h in used.items() if h == digest and other != pid), None)
                if clash:                                     # identity guard: one picture must never serve two shoes
                    raise ValueError(f"identical to the photo of {clash}, so it cannot be this shoe")
                img, colour = prepare_image(raw)
                _save_webp(img, target)
                manifest[pid] = {"source": link, "resolved": url,
                                 "file": target.name, "size": list(CANVAS), "bytes": target.stat().st_size,
                                 "color": colour, "sha1": digest, "saved_at": time.strftime("%Y-%m-%d %H:%M:%S")}
                colors[pid] = colour
                used[pid] = digest
                row.update(status="ready", color=colour, source=url, detail=f"{kind} link")
                break
            except Exception as exc:                          # one bad link must never stop the others
                errors.append(f"{kind}: {describe_exception(exc)}")
        else:
            prefix = row["detail"]
            if target.exists():                               # keep a photo from an earlier run
                row.update(status="cached", detail=prefix + "download failed; kept the earlier photo (" + "; ".join(errors) + ")")
            else:
                reason = "; ".join(errors) if errors else "no image link in the catalogue"
                row.update(status="placeholder", detail=prefix + reason)
        report.append(row)

    manifest_path.write_text(json.dumps(manifest, indent=2))
    colors_path.write_text(json.dumps(colors, indent=2))

    for r in report:
        r["short"] = short_note(r)
    if verbose:
        label = {"ready": "✅ downloaded", "cached": "♻️  saved before", "placeholder": "🌐 browser loads it"}
        print(f"{'ID':7}{'Shoe':32}{'Photo':22}Note")
        for r in report:
            print(f"{r['pid']:7}{r['name'][:30]:32}{label[r['status']]:22}{r['short']}")
    return report


def verify_assets(products, asset_dir):
    """Check every saved photo: exists, opens, is 800x600 WebP, and no two products share the same picture.
    Returns (problems list, {pid: sha1 of the saved file})."""
    asset_dir, problems, seen = Path(asset_dir), [], {}
    for p in products:
        f = asset_dir / f"{p['product_id']}.webp"
        if not f.exists():
            problems.append(f"{p['product_id']}: no photo file")
            continue
        try:
            with Image.open(f) as im:
                if im.format != "WEBP" or im.size != CANVAS:
                    problems.append(f"{p['product_id']}: expected {CANVAS} WEBP, got {im.size} {im.format}")
        except Exception as exc:
            problems.append(f"{p['product_id']}: unreadable ({exc})")
            continue
        h = hashlib.sha1(f.read_bytes()).hexdigest()
        if h in seen:
            problems.append(f"{p['product_id']}: same picture as {seen[h]}")
        seen[h] = p["product_id"]
    return problems, seen