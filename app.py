import requests
import re
import time
import io
import os
import json
from flask import Flask, render_template, request, jsonify, send_from_directory, redirect, abort, send_file, make_response

app = Flask(__name__)

def _noindex(html):
    resp = make_response(html)
    resp.headers["X-Robots-Tag"] = "noindex, nofollow, noarchive"
    return resp

# Public Firebase client key (same one the templates use client-side) — lets the
# server fetch a deal's master photo for link-preview meta tags.
FIREBASE_API_KEY = "AIzaSyDNpa-2O0RduvXa5qmmIfFoioKG4gyoCOs"
DRIVE_KEY = os.environ.get('DRIVE_KEY', '')
STREETVIEW_KEY = os.environ.get('STREETVIEW_KEY', '')
FIRESTORE_DEALS_URL = "https://firestore.googleapis.com/v1/projects/rgr-crm-941ab/databases/(default)/documents/dispoDeals"

def _fs_val(v, default=""):
    if not isinstance(v, dict):
        return default
    if "stringValue" in v:
        return v["stringValue"]
    if "integerValue" in v:
        try: return int(v["integerValue"])
        except: return v["integerValue"]
    if "doubleValue" in v:
        return v["doubleValue"]
    if "booleanValue" in v:
        return v["booleanValue"]
    if "timestampValue" in v:
        return v["timestampValue"]
    return default

def _fs_str(v, default=""):
    return _fs_val(v, default)

def _flat_fields(doc):
    f = doc.get("fields", {})
    return {k: _fs_str(v) for k, v in f.items()}

# Tiny TTL cache so deal pages don't hammer Firestore (quota is precious).
_DEAL_CACHE = {}
_DEAL_CACHE_TTL = 300

def _cache_get(key):
    hit = _DEAL_CACHE.get(key)
    if hit and hit[1] > time.time():
        return hit[0]
    return None

def _cache_get_stale(key):
    hit = _DEAL_CACHE.get(key)
    return hit[0] if hit else None

def _cache_set(key, val):
    _DEAL_CACHE[key] = (val, time.time() + _DEAL_CACHE_TTL)

def get_deal_by_id(deal_id):
    """Fetch a single deal doc by ID for server-rendered meta tags."""
    for d in get_all_deals():
        if d.get("_id") == deal_id:
            return d
    return None

def get_deal_by_slug(slug):
    """Fetch a deal doc by its slug for server-rendered meta tags. Returns a flat dict or None."""
    for d in get_all_deals():
        addr = d.get("address", "")
        dslug = (d.get("slug") or "").strip() or re.sub(r"[^a-zA-Z0-9]", "", addr)
        if dslug == slug:
            return d
    return None


# ── Private team apps, served under this domain ────────────────────────────
# The CRMs live on GitHub Pages; these routes proxy them so the team uses
# royalgroupsrealty.com addresses instead. Every response carries an
# X-Robots-Tag noindex header plus an injected meta robots tag, and the paths
# are linked from nowhere on the public site — unlisted by design. Access
# control stays in the apps themselves (Firebase sign-in + Firestore rules).
CRM_PROXY = {
    "gap": "https://lucarebuffi-rgr.github.io/crm/",
    "gas&z": "https://lucarebuffi-rgr.github.io/ga-stacked-and-zombies-crm/",
    "gasz": "https://lucarebuffi-rgr.github.io/ga-stacked-and-zombies-crm/",
    "dispohub": "https://lucarebuffi-rgr.github.io/dispo-hub/",
    "txs&z": "https://lucarebuffi-rgr.github.io/tx-stacked-and-zombies-crm/",
    "txsz": "https://lucarebuffi-rgr.github.io/tx-stacked-and-zombies-crm/",
}
_CRM_CACHE = {}
_CRM_CACHE_TTL = 120

def _crm_page(key):
    hit = _CRM_CACHE.get(key)
    if hit and hit[1] > time.time():
        return hit[0]
    r = requests.get(CRM_PROXY[key], timeout=15, headers={"User-Agent": "RGR-CRM-Proxy"})
    r.raise_for_status()
    html = r.text
    if 'name="robots"' not in html:
        html = html.replace("<head>", '<head>\n<meta name="robots" content="noindex, nofollow, noarchive">', 1)
    _CRM_CACHE[key] = (html, time.time() + _CRM_CACHE_TTL)
    return html

def _crm_response(key):
    try:
        html = _crm_page(key)
    except Exception:
        stale = _CRM_CACHE.get(key)
        if stale:
            html = stale[0]
        else:
            abort(502)
    resp = app.make_response(html)
    resp.headers["Content-Type"] = "text/html; charset=utf-8"
    resp.headers["X-Robots-Tag"] = "noindex, nofollow, noarchive"
    resp.headers["Cache-Control"] = "private, max-age=300"
    return resp

@app.route("/gap")
@app.route("/gap/")
def crm_gap():
    return _crm_response("gap")

@app.route("/gas&z")
@app.route("/gas&z/")
@app.route("/gasz")
@app.route("/gasz/")
def crm_gasz():
    return _crm_response("gas&z")

@app.route("/dispohub")
@app.route("/dispohub/")
def crm_dispohub():
    return _crm_response("dispohub")

@app.route("/txs&z")
@app.route("/txs&z/")
@app.route("/txsz")
@app.route("/txsz/")
def crm_txsz():
        return _crm_response("txs&z")
                            
# Make.com webhook URL
MAKE_WEBHOOK = "https://hook.us2.make.com/xa7uddev8m89ceqd97d9iurxyquirtn7"

# 301 Redirects from old Squarespace URLs
@app.route("/how-it-works")
def how_it_works_redirect():
    return redirect("/#how-it-works", code=301)

@app.route("/about-us")
def about_us_redirect():
    return redirect("/about", code=301)

@app.route("/contact-us")
def contact_us_redirect():
    return redirect("/contact", code=301)

@app.route("/privacy-policy")
def privacy_policy_redirect():
    return redirect("/privacy", code=301)

@app.route("/home")
def home_redirect():
    return redirect("/", code=301)

@app.route("/terms-of-service/")
def terms_of_service_redirect():
    return redirect("/terms", code=301)

@app.route("/sell-my-house-fast-parker-county-tx")
def redirect_parker_county_tx():
    return redirect("/counties/parker-county-tx", code=301)

@app.route("/sell-my-house-fast-jackson-county-ga")
def redirect_jackson_county_ga():
    return redirect("/counties/jackson-county-ga", code=301)

@app.route("/sell-my-house-fast-walton-county-ga")
def redirect_walton_county_ga():
    return redirect("/counties/walton-county-ga", code=301)

@app.route("/sell-my-house-fast-bexar-county-tx")
def redirect_bexar_county_tx():
    return redirect("/counties/bexar-county-tx", code=301)

@app.route("/sell-my-house-fast-jack-county-tx")
def redirect_jack_county_tx():
    return redirect("/counties/jack-county-tx", code=301)

@app.route("/sell-my-house-fast-angelina-county-tx")
def redirect_angelina_county_tx():
    return redirect("/counties/angelina-county-tx", code=301)

@app.route("/sell-my-house-fast-wise-county-tx")
def redirect_wise_county_tx():
    return redirect("/counties/wise-county-tx", code=301)

@app.route("/sell-my-house-fast-henderson-county-tx")
def redirect_henderson_county_tx():
    return redirect("/counties/henderson-county-tx", code=301)

@app.route("/sell-my-house-fast-carroll-county-ga")
def redirect_carroll_county_ga():
    return redirect("/counties/carroll-county-ga", code=301)

@app.route("/sell-my-house-fast-lamar-county-tx")
def redirect_lamar_county_tx():
    return redirect("/counties/lamar-county-tx", code=301)

@app.route("/sell-my-house-fast-meriwether-county-ga")
def redirect_meriwether_county_ga():
    return redirect("/counties/meriwether-county-ga", code=301)

@app.route("/sell-my-house-fast-ellis-county-tx")
def redirect_ellis_county_tx():
    return redirect("/counties/ellis-county-tx", code=301)

# Core Pages
@app.route("/")
def index():
    return render_template("index.html")

@app.route("/about")
def about():
    return render_template("about.html")

@app.route("/contact")
def contact():
    return render_template("contact.html")

@app.route("/privacy")
def privacy():
    return render_template("privacy.html")

@app.route("/terms")
def terms():
    return render_template("terms.html")

@app.route("/blog")
def blog():
    return render_template("blog.html")


@app.route("/robots.txt")
def robots_txt():
    body = "User-agent: *\nAllow: /\nDisallow: /api/\n\nSitemap: https://www.royalgroupsrealty.com/sitemap.xml\n"
    resp = app.make_response(body)
    resp.headers["Content-Type"] = "text/plain; charset=utf-8"
    return resp

@app.route("/sitemap.xml")
def sitemap():
    return send_from_directory(".", "sitemap.xml")

# Unlisted deal landing pages (no nav links, no sitemap — only reachable with the link)
@app.route("/deals")
def deals_index():
    return _noindex(render_template("deals_mobile.html" if is_mobile() else "deals.html"))

RENTCAST_API_KEY = os.environ.get("RENTCAST_API_KEY", "")
_RENT_CACHE_FILE = os.path.join(os.path.dirname(__file__), "rent_cache.json")
_RENT_CACHE = {}
_RENT_TTL = 30 * 24 * 3600  # 30 days — rents move slowly; also conserves the free quota

def _load_rent_cache():
    try:
        with open(_RENT_CACHE_FILE) as f:
            data = json.load(f)
            # data: {key: [timestamp, [rent, low, high]]}
            for k, v in data.items():
                _RENT_CACHE[k] = (v[0], tuple(v[1]))
    except Exception:
        pass

def _save_rent_cache():
    try:
        data = {k: [ts, list(vals)] for k, (ts, vals) in _RENT_CACHE.items()}
        with open(_RENT_CACHE_FILE, "w") as f:
            json.dump(data, f)
    except Exception:
        pass

_load_rent_cache()

def _type_tokens(d):
    """Canonical property-type token set for a deal. Deals store ONE string
    field (propertyType); multi-type deals join their types into it
    (', ' from DispoHub's buyer-search prefill, or hand-typed separators)."""
    raw = str(d.get("propertyType") or "").lower()
    out = set()
    for part in re.split(r"[,/+&;]|\band\b", raw):
        p = " ".join(part.split())
        if not p:
            continue
        if p in ("sfr", "single", "single family", "single-family"):
            out.add("sfr")
        elif p in ("mh", "mb", "mobile", "mobile home", "manufactured",
                   "manufactured home", "manufactured housing"):
            out.add("mobile")
        elif p in ("multi", "multi-family", "multifamily", "multi family",
                   "duplex", "triplex", "quad", "quadplex"):
            out.add("multi")
        elif p in ("land", "lot", "vacant land", "vacant lot"):
            out.add("land")
        else:
            out.add(p)
    return out

def _is_land_only(d):
    """True ONLY when Land is the deal's sole property type.
    Land + anything else (MH+Land, SFR+Land, …) is a normal deal."""
    return _type_tokens(d) == {"land"}

def _rentcast_property_type(d):
    t = str(d.get("propertyType") or "").lower()
    if any(k in t for k in ("mobile", "manufactured", "mh", "mb")):
        return "Manufactured"
    if any(k in t for k in ("single", "sfr")):
        return "SingleFamily"
    if "condo" in t:
        return "Condo"
    if "townh" in t:
        return "Townhouse"
    if "multi" in t or "duplex" in t:
        return "MultiFamily"
    return "SingleFamily"

# RENTCAST KILL SWITCH (2026-11-18): RentCast's free Developer plan bills
# $0.20 per request past 50/mo — the site burned the quota and was charged
# $24 in overage, because the file cache does not survive Render restarts
# (ephemeral filesystem) and the code never stops retrying once quota is
# gone. API calls stay OFF until a persistent (Firestore-backed) cache +
# a monthly cap + exhaustion handling land. Flip to True only then.
# Manual rentLow/rentHigh overrides (set in DispoHub) are unaffected —
# they never call RentCast.
RENTCAST_ENABLED = False

def get_rent_estimate(d):
    """(rent, low, high) via RentCast long-term AVM, cached 30 days. All None on any failure."""
    if _is_land_only(d):
        # Land-only has no rent: never call RentCast, never serve a cached value.
        return (None, None, None)
    # MANUAL OVERRIDE (set in DispoHub as rentLow/rentHigh): beats the cache
    # and RentCast, never burns quota. Both ends required; a single end
    # falls through to the normal path. Headline rent is the midpoint.
    try:
        o_low = int(float(d.get("rentLow"))) if d.get("rentLow") not in (None, "") else None
        o_high = int(float(d.get("rentHigh"))) if d.get("rentHigh") not in (None, "") else None
    except (TypeError, ValueError):
        o_low = o_high = None
    if o_low and o_high:
        if o_low > o_high:
            o_low, o_high = o_high, o_low
        return ((o_low + o_high) // 2, o_low, o_high)
    if not RENTCAST_ENABLED:
        # Kill switch (2026-11-18): no RentCast API calls at all.
        return (None, None, None)
    key = d.get("_id") or d.get("slug") or ""
    now = time.time()
    hit = _RENT_CACHE.get(key)
    if hit and now - hit[0] < _RENT_TTL:
        return hit[1]
    if not RENTCAST_API_KEY:
        return (None, None, None)
    try:
        addr = ", ".join(x for x in (d.get("address"), d.get("city"), d.get("state"), d.get("zip")) if x)
        if not addr:
            return (None, None, None)
        params = {"address": addr, "propertyType": _rentcast_property_type(d), "compCount": 5}
        for f, rk in (("beds", "bedrooms"), ("baths", "bathrooms"), ("sqft", "squareFootage")):
            try:
                if d.get(f) not in (None, ""):
                    params[rk] = float(d[f])
            except (TypeError, ValueError):
                pass
        r = requests.get("https://api.rentcast.io/v1/avm/rent/long-term",
                         params=params, headers={"X-Api-Key": RENTCAST_API_KEY, "Accept": "application/json"},
                         timeout=10)
        r.raise_for_status()
        j = r.json()
        rent = int(j.get("rent")) if j.get("rent") else None
        low = int(j.get("rentRangeLow")) if j.get("rentRangeLow") else None
        high = int(j.get("rentRangeHigh")) if j.get("rentRangeHigh") else None
        if rent:
            _RENT_CACHE[key] = (now, (rent, low, high))
            _save_rent_cache()
        return (rent, low, high)
    except Exception as e:
        print("rentcast failed:", e)
        return (None, None, None)

def get_all_deals():
    """All active deals, cached server-side. Public pages read from here, never Firestore directly."""
    hit = _cache_get("all_deals")
    if hit is not None:
        return hit
    try:
        r = requests.get(FIRESTORE_DEALS_URL, params={"key": FIREBASE_API_KEY, "pageSize": 100}, timeout=8)
        r.raise_for_status()
        deals = []
        for doc in r.json().get("documents", []):
            d = _flat_fields(doc)
            d["_id"] = doc.get("name", "").split("/")[-1]
            if d.get("stage") not in ("dead", "closed"):
                if _is_land_only(d):
                    # Land-only deals never carry a rent estimate (templates show "—").
                    d["estRent"] = d["estRentLow"] = d["estRentHigh"] = None
                else:
                    rent, rent_low, rent_high = get_rent_estimate(d)
                    d["estRent"] = rent
                    d["estRentLow"] = rent_low
                    d["estRentHigh"] = rent_high
                # Resolve masterPhotoId to a stable URL for clients that don't know the new field yet.
                if d.get("masterPhotoId") and not d.get("masterPhoto"):
                    d["masterPhoto"] = "https://drive.google.com/thumbnail?id=" + str(d["masterPhotoId"]) + "&sz=s1200"
                deals.append(d)
        _cache_set("all_deals", deals)
        return deals
    except Exception as e:
        print("deals fetch failed:", e)
        # Serve stale data rather than nothing during a transient outage.
        return _cache_get_stale("all_deals") or []

@app.route("/api/deals")
def api_deals():
    return _noindex(jsonify(get_all_deals()))

@app.route("/api/deal/<key>")
def api_deal(key):
    if "." in key:
        abort(404)
    deals = get_all_deals()
    if not deals:
        # Cache is empty (e.g. Firestore quota throttled) — not "not found".
        return jsonify({"error": "temporarily unavailable"}), 503
    for d in deals:
        addr = d.get("address", "")
        dslug = (d.get("slug") or "").strip() or re.sub(r"[^a-zA-Z0-9]", "", addr)
        if dslug == key or d.get("_id") == key:
            return jsonify(d)
    abort(404)

def is_mobile():
    ua = request.headers.get("User-Agent", "").lower()
    return any(x in ua for x in ("iphone", "ipod", "android", "mobile", "blackberry", "iemobile", "opera mini"))

def _og_for_deal(deal):
    if not deal:
        return {}
    addr = deal.get("address", "")
    city = ", ".join(x for x in [deal.get("city", ""), deal.get("state", "")] if x)
    zipc = deal.get("zip", "")
    full_addr = addr + (", " + city if city else "") + (" " + zipc if zipc else "")
    ap = deal.get("askPrice")
    ask_str = "$" + format(int(ap), ",d") if ap else "contact for price"
    return {
        "og_title": full_addr,
        "og_description": "Off-market investment opportunity: %s — price %s" % (full_addr, ask_str),
    }

_OGIMG_CACHE = {}
_OGIMG_TTL = 24 * 3600

def _drive_folder_id(url):
    m = re.search(r"folders/([a-zA-Z0-9_-]+)", str(url or ""))
    return m.group(1) if m else ""

def _thumb_base(u):
    return re.sub(r"=s\d+.*$", "", str(u or ""))

def _og_photo_bytes(deal):
    """Deal's master photo (matched by file ID) or first Drive photo, else Street View, else None."""
    fid = _drive_folder_id(deal.get("driveFolderUrl"))
    if fid:
        try:
            q = "'%s' in parents and mimeType contains 'image/' and trashed = false" % fid
            r = requests.get("https://www.googleapis.com/drive/v3/files",
                             params={"q": q, "key": DRIVE_KEY, "fields": "files(id,thumbnailLink)", "pageSize": 20},
                             headers={"Referer": "https://www.royalgroupsrealty.com/"},
                             timeout=10)
            r.raise_for_status()
            files = r.json().get("files", [])
            if files:
                # Match by masterPhotoId (file ID) first, then legacy masterPhoto URL, then first file
                master_id = deal.get("masterPhotoId")
                pick = next((f for f in files if master_id and f.get("id") == master_id), None)
                if not pick:
                    master_base = _thumb_base(deal.get("masterPhoto"))
                    pick = next((f for f in files if master_base and _thumb_base(f.get("thumbnailLink")) == master_base), files[0])
                tlink = re.sub(r"=s\d+.*$", "=s1600", pick.get("thumbnailLink") or "")
                if tlink:
                    ir = requests.get(tlink, timeout=15)
                    ir.raise_for_status()
                    return ir.content
        except Exception as e:
            print("og photo failed:", e)
    # Fallback: Street View image for deals without Drive photos
    try:
        addr = ", ".join([deal.get("address", ""), deal.get("city", ""), deal.get("state", ""), deal.get("zip", "")]).strip(", ")
        if addr and STREETVIEW_KEY:
            sv_url = "https://maps.googleapis.com/maps/api/streetview?size=1200x800&location=" + requests.utils.quote(addr) + "&key=" + STREETVIEW_KEY
            sr = requests.get(sv_url, timeout=15)
            sr.raise_for_status()
            return sr.content
    except Exception as e:
        print("og streetview failed:", e)
    return None

@app.route("/og-image/<key>")
def og_image(key):
    """Link-preview thumbnail: the deal's real photo with a branded strip, else a branded card."""
    from PIL import Image, ImageDraw, ImageFont
    deal = None
    for d in get_all_deals():
        addr = d.get("address", "")
        dslug = (d.get("slug") or "").strip() or re.sub(r"[^a-zA-Z0-9]", "", addr)
        if dslug == key or d.get("_id") == key:
            deal = d
            break
    W, H = 1200, 630
    hit = _OGIMG_CACHE.get(key)
    if hit and time.time() - hit[0] < _OGIMG_TTL:
        buf = io.BytesIO(hit[1]); buf.seek(0)
        return send_file(buf, mimetype="image/png")
    photo = _og_photo_bytes(deal) if deal else None
    if photo:
        try:
            img = Image.open(io.BytesIO(photo)).convert("RGB")
            # cover-crop to 1200x630
            sr = img.width / img.height
            tr = W / H
            if sr > tr:
                nw = int(img.height * tr); x0 = (img.width - nw) // 2
                img = img.crop((x0, 0, x0 + nw, img.height))
            else:
                nh = int(img.width / tr); y0 = (img.height - nh) // 2
                img = img.crop((0, y0, img.width, y0 + nh))
            img = img.resize((W, H), Image.LANCZOS)
            dr = ImageDraw.Draw(img, "RGBA")
            # bottom branded strip
            dr.rectangle([0, H - 130, W, H], fill=(13, 27, 42, 235))
            dr.rectangle([0, H - 130, W, H - 126], fill=(200, 147, 42, 255))
            def font(name, size):
                try:
                    return ImageFont.truetype("/usr/share/fonts/truetype/dejavu/%s.ttf" % name, size)
                except Exception:
                    return ImageFont.load_default()
            addr = deal.get("address", "")
            city = ", ".join(x for x in [deal.get("city", ""), deal.get("state", "")] if x)
            full = (addr + (", " + city if city else "")).strip()
            ap = deal.get("askPrice")
            price = "$" + format(int(ap), ",d") if ap else ""
            dr.text((40, H - 112), "OFF-MARKET DEAL" + ("  ·  Price " + price if price else ""),
                    font=font("DejaVuSans-Bold", 36), fill=(232, 184, 75, 255))
            dr.text((40, H - 62), full[:60], font=font("DejaVuSerif-Bold", 40), fill=(255, 255, 255, 255))
            buf = io.BytesIO()
            img.save(buf, "PNG")
            data = buf.getvalue()
            _OGIMG_CACHE[key] = (time.time(), data)
            buf.seek(0)
            return send_file(buf, mimetype="image/png")
        except Exception as e:
            print("og composite failed:", e)
    # fallback: branded card (no photo available)
    img = Image.new("RGB", (W, H), (13, 27, 42))
    dr = ImageDraw.Draw(img)
    # gold top + bottom bars
    dr.rectangle([0, 0, W, 14], fill=(200, 147, 42))
    dr.rectangle([0, H - 14, W, H], fill=(200, 147, 42))
    def font(name, size):
        for path in (f"/usr/share/fonts/truetype/dejavu/{name}.ttf",):
            try:
                return ImageFont.truetype(path, size)
            except Exception:
                pass
        return ImageFont.load_default()
    f_label = font("DejaVuSans-Bold", 44)
    f_addr = font("DejaVuSerif-Bold", 72)
    f_price = font("DejaVuSans-Bold", 96)
    f_brand = font("DejaVuSans", 40)
    addr = deal.get("address", "") if deal else ""
    city = ", ".join(x for x in [deal.get("city", ""), deal.get("state", "")] if x) if deal else ""
    zipc = deal.get("zip", "") if deal else ""
    full = addr + (", " + city if city else "") + (" " + zipc if zipc else "")
    ap = deal.get("askPrice") if deal else None
    price = "$" + format(int(ap), ",d") if ap else ""
    dr.text((80, 70), "OFF-MARKET DEAL", font=f_label, fill=(232, 184, 75))
    # wrap address to fit
    y = 150
    words, line = full.split(), ""
    for w in words:
        t = (line + " " + w).strip()
        if dr.textlength(t, font=f_addr) < W - 160:
            line = t
        else:
            dr.text((80, y), line, font=f_addr, fill=(255, 255, 255)); y += 88; line = w
    if line:
        dr.text((80, y), line, font=f_addr, fill=(255, 255, 255)); y += 88
    if price:
        dr.text((80, y + 20), "Price " + price, font=f_price, fill=(232, 184, 75))
    dr.text((80, H - 100), "Royal Groups Realty", font=f_brand, fill=(160, 170, 185))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    buf.seek(0)
    return send_file(buf, mimetype="image/png")

@app.route("/deals/<deal_id>")
def deal_page(deal_id):
    tpl = "deal_mobile.html" if is_mobile() else "deal.html"
    return _noindex(render_template(tpl, deal_id=deal_id, **_og_for_deal(get_deal_by_id(deal_id))))

# Pretty deal URLs: royalgroupsrealty.com/63SVillaRd (slug from the street address).
# Registered after every specific route so /about, /contact, /blog, etc. still win.
@app.route("/<slug>")
def deal_page_slug(slug):
    if "." in slug:
        abort(404)
    deal = get_deal_by_slug(slug)
    # Real 404 for URLs that aren't a deal (typos, old Squarespace links, junk).
    # Without this, every unknown one-segment URL returned a 200 "deal" page,
    # which Google reports as a Soft 404. If Firestore is unreachable (no deals
    # loaded at all) we still render, so real deal links never break.
    if deal is None and get_all_deals():
        abort(404)
    tpl = "deal_mobile.html" if is_mobile() else "deal.html"
    return _noindex(render_template(tpl, deal_slug=slug, **_og_for_deal(deal)))

# Texas County Pages
@app.route("/counties/cooke-county-tx")
def cooke_county_tx():
    return render_template("counties/cooke-county-tx.html")

@app.route("/counties/grayson-county-tx")
def grayson_county_tx():
    return render_template("counties/grayson-county-tx.html")

@app.route("/counties/fannin-county-tx")
def fannin_county_tx():
    return render_template("counties/fannin-county-tx.html")

@app.route("/counties/lamar-county-tx")
def lamar_county_tx():
    return render_template("counties/lamar-county-tx.html")

@app.route("/counties/hopkins-county-tx")
def hopkins_county_tx():
    return render_template("counties/hopkins-county-tx.html")

@app.route("/counties/hunt-county-tx")
def hunt_county_tx():
    return render_template("counties/hunt-county-tx.html")

@app.route("/counties/collin-county-tx")
def collin_county_tx():
    return render_template("counties/collin-county-tx.html")

@app.route("/counties/denton-county-tx")
def denton_county_tx():
    return render_template("counties/denton-county-tx.html")

@app.route("/counties/wise-county-tx")
def wise_county_tx():
    return render_template("counties/wise-county-tx.html")

@app.route("/counties/jack-county-tx")
def jack_county_tx():
    return render_template("counties/jack-county-tx.html")

@app.route("/counties/parker-county-tx")
def parker_county_tx():
    return render_template("counties/parker-county-tx.html")

@app.route("/counties/tarrant-county-tx")
def tarrant_county_tx():
    return render_template("counties/tarrant-county-tx.html")

@app.route("/counties/dallas-county-tx")
def dallas_county_tx():
    return render_template("counties/dallas-county-tx.html")

@app.route("/counties/rockwall-county-tx")
def rockwall_county_tx():
    return render_template("counties/rockwall-county-tx.html")

@app.route("/counties/kaufman-county-tx")
def kaufman_county_tx():
    return render_template("counties/kaufman-county-tx.html")

@app.route("/counties/gregg-county-tx")
def gregg_county_tx():
    return render_template("counties/gregg-county-tx.html")

@app.route("/counties/wood-county-tx")
def wood_county_tx():
    return render_template("counties/wood-county-tx.html")

@app.route("/counties/smith-county-tx")
def smith_county_tx():
    return render_template("counties/smith-county-tx.html")

@app.route("/counties/henderson-county-tx")
def henderson_county_tx():
    return render_template("counties/henderson-county-tx.html")

@app.route("/counties/navarro-county-tx")
def navarro_county_tx():
    return render_template("counties/navarro-county-tx.html")

@app.route("/counties/ellis-county-tx")
def ellis_county_tx():
    return render_template("counties/ellis-county-tx.html")

@app.route("/counties/hill-county-tx")
def hill_county_tx():
    return render_template("counties/hill-county-tx.html")

@app.route("/counties/johnson-county-tx")
def johnson_county_tx():
    return render_template("counties/johnson-county-tx.html")

@app.route("/counties/hood-county-tx")
def hood_county_tx():
    return render_template("counties/hood-county-tx.html")

@app.route("/counties/mclennan-county-tx")
def mclennan_county_tx():
    return render_template("counties/mclennan-county-tx.html")

@app.route("/counties/bell-county-tx")
def bell_county_tx():
    return render_template("counties/bell-county-tx.html")

@app.route("/counties/bee-county-tx")
def bee_county_tx():
    return render_template("counties/bee-county-tx.html")

@app.route("/counties/williamson-county-tx")
def williamson_county_tx():
    return render_template("counties/williamson-county-tx.html")

@app.route("/counties/orange-county-tx")
def orange_county_tx():
    return render_template("counties/orange-county-tx.html")

@app.route("/counties/jefferson-county-tx")
def jefferson_county_tx():
    return render_template("counties/jefferson-county-tx.html")

@app.route("/counties/angelina-county-tx")
def angelina_county_tx():
    return render_template("counties/angelina-county-tx.html")

@app.route("/counties/victoria-county-tx")
def victoria_county_tx():
    return render_template("counties/victoria-county-tx.html")

@app.route("/counties/bexar-county-tx")
def bexar_county_tx():
    return render_template("counties/bexar-county-tx.html")

@app.route("/counties/harris-county-tx")
def harris_county_tx():
    return render_template("counties/harris-county-tx.html")

@app.route("/counties/comal-county-tx")
def comal_county_tx():
    return render_template("counties/comal-county-tx.html")

# Georgia County Pages
@app.route("/counties/dawson-county-ga")
def dawson_county_ga():
    return render_template("counties/dawson-county-ga.html")

@app.route("/counties/floyd-county-ga")
def floyd_county_ga():
    return render_template("counties/floyd-county-ga.html")

@app.route("/counties/bartow-county-ga")
def bartow_county_ga():
    return render_template("counties/bartow-county-ga.html")

@app.route("/counties/cherokee-county-ga")
def cherokee_county_ga():
    return render_template("counties/cherokee-county-ga.html")

@app.route("/counties/forsyth-county-ga")
def forsyth_county_ga():
    return render_template("counties/forsyth-county-ga.html")

@app.route("/counties/hall-county-ga")
def hall_county_ga():
    return render_template("counties/hall-county-ga.html")

@app.route("/counties/jackson-county-ga")
def jackson_county_ga():
    return render_template("counties/jackson-county-ga.html")

@app.route("/counties/barrow-county-ga")
def barrow_county_ga():
    return render_template("counties/barrow-county-ga.html")

@app.route("/counties/gwinnett-county-ga")
def gwinnett_county_ga():
    return render_template("counties/gwinnett-county-ga.html")

@app.route("/counties/dekalb-county-ga")
def dekalb_county_ga():
    return render_template("counties/dekalb-county-ga.html")

@app.route("/counties/cobb-county-ga")
def cobb_county_ga():
    return render_template("counties/cobb-county-ga.html")

@app.route("/counties/fulton-county-ga")
def fulton_county_ga():
    return render_template("counties/fulton-county-ga.html")

@app.route("/counties/douglas-county-ga")
def douglas_county_ga():
    return render_template("counties/douglas-county-ga.html")

@app.route("/counties/polk-county-ga")
def polk_county_ga():
    return render_template("counties/polk-county-ga.html")

@app.route("/counties/paulding-county-ga")
def paulding_county_ga():
    return render_template("counties/paulding-county-ga.html")

@app.route("/counties/carroll-county-ga")
def carroll_county_ga():
    return render_template("counties/carroll-county-ga.html")

@app.route("/counties/clayton-county-ga")
def clayton_county_ga():
    return render_template("counties/clayton-county-ga.html")

@app.route("/counties/rockdale-county-ga")
def rockdale_county_ga():
    return render_template("counties/rockdale-county-ga.html")

@app.route("/counties/walton-county-ga")
def walton_county_ga():
    return render_template("counties/walton-county-ga.html")

@app.route("/counties/fayette-county-ga")
def fayette_county_ga():
    return render_template("counties/fayette-county-ga.html")

@app.route("/counties/coweta-county-ga")
def coweta_county_ga():
    return render_template("counties/coweta-county-ga.html")

@app.route("/counties/henry-county-ga")
def henry_county_ga():
    return render_template("counties/henry-county-ga.html")

@app.route("/counties/newton-county-ga")
def newton_county_ga():
    return render_template("counties/newton-county-ga.html")

@app.route("/counties/spalding-county-ga")
def spalding_county_ga():
    return render_template("counties/spalding-county-ga.html")

@app.route("/counties/pike-county-ga")
def pike_county_ga():
    return render_template("counties/pike-county-ga.html")

@app.route("/counties/troup-county-ga")
def troup_county_ga():
    return render_template("counties/troup-county-ga.html")

@app.route("/counties/meriwether-county-ga")
def meriwether_county_ga():
    return render_template("counties/meriwether-county-ga.html")

@app.route("/counties/lamar-county-ga")
def lamar_county_ga():
    return render_template("counties/lamar-county-ga.html")

@app.route("/counties/monroe-county-ga")
def monroe_county_ga():
    return render_template("counties/monroe-county-ga.html")

@app.route("/counties/butts-county-ga")
def butts_county_ga():
    return render_template("counties/butts-county-ga.html")

@app.route("/counties/upson-county-ga")
def upson_county_ga():
    return render_template("counties/upson-county-ga.html")

@app.route("/counties/houston-county-ga")
def houston_county_ga():
    return render_template("counties/houston-county-ga.html")

@app.route("/counties/richmond-county-ga")
def richmond_county_ga():
    return render_template("counties/richmond-county-ga.html")

@app.route("/counties/emanuel-county-ga")
def emanuel_county_ga():
    return render_template("counties/emanuel-county-ga.html")

@app.route("/counties/liberty-county-ga")
def liberty_county_ga():
    return render_template("counties/liberty-county-ga.html")

# Blog Posts
@app.route("/blog/sell-house-fast-dallas-tx")
def blog_sell_house_fast_dallas_tx():
    return render_template("blog/sell-house-fast-dallas-tx.html")

@app.route("/blog/sell-house-fast-atlanta-ga")
def blog_sell_house_fast_atlanta_ga():
    return render_template("blog/sell-house-fast-atlanta-ga.html")

@app.route("/blog/avoid-foreclosure-texas")
def blog_avoid_foreclosure_texas():
    return render_template("blog/avoid-foreclosure-texas.html")

@app.route("/blog/selling-inherited-home-georgia")
def blog_selling_inherited_home_georgia():
    return render_template("blog/selling-inherited-home-georgia.html")

@app.route("/blog/cash-offer-vs-traditional-home-sale")
def blog_cash_offer_vs_traditional_home_sale():
    return render_template("blog/cash-offer-vs-traditional-home-sale.html")

@app.route("/blog/sell-house-as-is-dfw")
def blog_sell_house_as_is_dfw():
    return render_template("blog/sell-house-as-is-dfw.html")

@app.route("/blog/selling-house-during-divorce-texas")
def blog_selling_house_during_divorce_texas():
    return render_template("blog/selling-house-during-divorce-texas.html")

@app.route("/blog/sell-house-during-divorce-georgia")
def blog_sell_house_during_divorce_georgia():
    return render_template("blog/sell-house-during-divorce-georgia.html")

@app.route("/blog/probate-real-estate-texas-georgia")
def blog_probate_real_estate_texas_georgia():
    return render_template("blog/probate-real-estate-texas-georgia.html")

@app.route("/blog/selling-partial-interest-property")
def blog_selling_partial_interest_property():
    return render_template("blog/selling-partial-interest-property.html")

@app.route("/blog/sell-house-property-tax-delinquency")
def blog_sell_house_property_tax_delinquency():
    return render_template("blog/sell-house-property-tax-delinquency.html")

@app.route("/blog/sell-house-financial-hardship-bankruptcy")
def blog_sell_house_financial_hardship_bankruptcy():
    return render_template("blog/sell-house-financial-hardship-bankruptcy.html")

@app.route("/blog/sell-house-with-liens")
def blog_sell_house_with_liens():
    return render_template("blog/sell-house-with-liens.html")

@app.route("/blog/sell-fire-damaged-house")
def blog_sell_fire_damaged_house():
    return render_template("blog/sell-fire-damaged-house.html")

@app.route("/blog/sell-house-code-violations")
def blog_sell_house_code_violations():
    return render_template("blog/sell-house-code-violations.html")

@app.route("/blog/sell-house-problem-tenants-landlord")
def blog_sell_house_problem_tenants_landlord():
    return render_template("blog/sell-house-problem-tenants-landlord.html")

@app.route("/blog/sell-house-fast-marietta-ga")
def blog_sell_house_fast_marietta_ga():
    return render_template("blog/sell-house-fast-marietta-ga.html")

@app.route("/blog/sell-house-fast-gwinnett-county-ga")
def blog_sell_house_fast_gwinnett_county_ga():
    return render_template("blog/sell-house-fast-gwinnett-county-ga.html")

@app.route("/blog/sell-house-fast-fort-worth-tx")
def blog_fort_worth():
    return render_template("blog/sell-house-fast-fort-worth-tx.html")

@app.route("/blog/sell-house-fast-houston-tx")
def blog_sell_house_fast_houston_tx():
    return render_template("blog/sell-house-fast-houston-tx.html")

@app.route("/blog/cash-offers-real-estate-agents")
def blog_agents():
    return render_template("blog/cash-offers-real-estate-agents.html")

@app.route('/blog/how-long-does-it-take-to-sell-a-house-for-cash')
def blog_timeline():
    return render_template('blog/how-long-does-it-take-to-sell-a-house-for-cash.html')

@app.route('/blog/what-happens-to-your-mortgage-when-you-sell-for-cash')
def blog_mortgage():
    return render_template('blog/what-happens-to-your-mortgage-when-you-sell-for-cash.html')

@app.route('/blog/sell-house-fast-columbia-county-ga')
def blog_columbia():
    return render_template('blog/sell-house-fast-columbia-county-ga.html')

@app.route('/blog/sell-house-fast-san-antonio-tx')
def blog_san_antonio():
    return render_template('blog/sell-house-fast-san-antonio-tx.html')

@app.route('/blog/cash-home-buyer-vs-ibuyer')
def blog_ibuyer():
    return render_template('blog/cash-home-buyer-vs-ibuyer.html')

@app.route('/blog/do-you-pay-taxes-when-you-sell-your-house-for-cash')
def blog_taxes():
    return render_template('blog/do-you-pay-taxes-when-you-sell-your-house-for-cash.html')

@app.route('/blog/avoid-foreclosure-georgia')
def blog_foreclosure_ga():
    return render_template('blog/avoid-foreclosure-georgia.html')

@app.route('/blog/sell-manufactured-mobile-home-for-cash')
def blog_manufactured():
    return render_template('blog/sell-manufactured-mobile-home-for-cash.html')

@app.route('/blog/complete-guide-sell-house-for-cash-texas-georgia')
def blog_complete_guide():
    return render_template('blog/complete-guide-sell-house-for-cash-texas-georgia.html')

@app.route('/blog/probate-attorneys-guide-inherited-property-texas')
def blog_probate_attorneys_tx():
    return render_template('blog/probate-attorneys-guide-inherited-property-texas.html')

@app.route('/blog/probate-attorneys-guide-inherited-property-georgia')
def blog_probate_attorneys_ga():
    return render_template('blog/probate-attorneys-guide-inherited-property-georgia.html')

@app.route("/blog/sell-house-fast-atlanta-metro-ga")
def blog_sell_house_fast_atlanta_metro_ga():
    return render_template("blog/sell-house-fast-atlanta-metro-ga.html")

@app.route('/blog/sell-house-fast-austin-tx')
def blog_austin():
    return render_template('blog/sell-house-fast-austin-tx.html')

@app.route('/blog/sell-land-comal-county-tx')
def blog_comal_land():
    return render_template('blog/sell-land-comal-county-tx.html')

@app.route('/blog/sell-hoarder-house')
def blog_hoarder_house():
    return render_template('blog/sell-hoarder-house.html')

@app.route('/blog/sell-vacant-land-fast')
def blog_vacant_land():
    return render_template('blog/sell-vacant-land-fast.html')

@app.route('/blog/cash-home-buyer-rural-georgia')
def blog_rural_georgia():
    return render_template('blog/cash-home-buyer-rural-georgia.html')

@app.route('/blog/sell-house-foundation-issues')
def blog_foundation_issues():
    return render_template('blog/sell-house-foundation-issues.html')

@app.route('/blog/selling-inherited-home-texas')
def blog_inherited_texas():
    return render_template('blog/selling-inherited-home-texas.html')

@app.route('/blog/how-much-do-cash-home-buyers-pay')
def blog_cash_buyer_percentage():
    return render_template('blog/how-much-do-cash-home-buyers-pay.html')

@app.route('/blog/sell-house-fast-augusta-ga')
def blog_augusta():
    return render_template('blog/sell-house-fast-augusta-ga.html')

@app.route('/blog/sell-house-fast-savannah-ga')
def blog_savannah():
    return render_template('blog/sell-house-fast-savannah-ga.html')

@app.route('/counties/travis-county-tx')
def county_travis_tx():
    return render_template('counties/travis-county-tx.html')

@app.route('/blog/real-estate-glossary-for-home-sellers')
def blog_glossary():
    return render_template('blog/real-estate-glossary-for-home-sellers.html')

@app.route('/blog/sell-house-with-mold-water-damage')
def blog_mold_water_damage():
    return render_template('blog/sell-house-with-mold-water-damage.html')

@app.route('/blog/sell-house-with-reverse-mortgage')
def blog_reverse_mortgage():
    return render_template('blog/sell-house-with-reverse-mortgage.html')

@app.route('/blog/sell-house-fast-columbus-ga')
def blog_columbus():
    return render_template('blog/sell-house-fast-columbus-ga.html')

@app.route('/blog/house-not-selling-expired-listing')
def blog_house_not_selling():
    return render_template('blog/house-not-selling-expired-listing.html')

@app.route('/blog/sell-house-roof-hail-storm-damage')
def blog_roof_hail_damage():
    return render_template('blog/sell-house-roof-hail-storm-damage.html')

# Lead Form Submission
@app.route("/submit", methods=["POST"])
def submit():
    data     = request.get_json(silent=True) or {}
    honeypot = str(data.get("website", "")).strip()
    if honeypot:
        return jsonify({"success": False, "message": "Invalid submission."}), 400
    name    = str(data.get("name", "")).strip()
    phone   = str(data.get("phone", "")).strip()
    address = str(data.get("address", "")).strip()
    email   = str(data.get("email", "")).strip()

    if not all([name, phone, address, email]):
        return jsonify({"success": False, "message": "All fields are required."}), 400

    # Forward EVERY field the form sends (asking price, page_source, consent,
    # etc.) — not just the four required ones. Only the honeypot is dropped.
    payload = {k: (v.strip() if isinstance(v, str) else v)
               for k, v in data.items() if k != "website"}

    try:
        requests.post(MAKE_WEBHOOK, json=payload, timeout=10)
    except Exception as e:
        print(f"Make.com error: {e}")

    return jsonify({"success": True, "message": "Thanks! We'll be in touch within 24 hours."})

if __name__ == "__main__":
    app.run(debug=True)
