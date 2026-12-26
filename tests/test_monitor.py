"""Offline tests: parsers run against sample HTML shaped like each platform's markup.
Run: python -m pytest tests -q   (or: python tests/test_monitor.py)
"""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import monitor as m

WOO = """<ul class="products">
<li class="product type-product status-publish instock"><a class="woocommerce-LoopProduct-link" href="/product/op13-booster-box/">
<h2 class="woocommerce-loop-product__title">One Piece OP13 Booster Box</h2><span class="price"><span class="amount">R2,499.00</span></span></a></li>
<li class="product type-product outofstock"><a class="woocommerce-LoopProduct-link" href="/product/op12-case/">
<h2 class="woocommerce-loop-product__title">One Piece OP12 Case</h2><span class="price"><del>R30,000.00</del><ins>R28,500.00</ins></span></a></li></ul>"""

PRESTA = """<article class="product-miniature" data-id-product="7"><h3 class="product-title"><a href="https://store.ai-fest.co.za/x/7-op17-box.html">OP17 Booster Box</a></h3>
<span class="price">R 1 899,00</span></article>
<article class="product-miniature"><div class="product-flag out_of_stock">Out-of-Stock</div><h3 class="product-title"><a href="https://store.ai-fest.co.za/x/8-eb04.html">EB04 Booster Box</a></h3>
<span class="price">R 1 100,00</span></article>"""

GENERIC = """<div class="grid"><div class="card"><a href="/product/one-piece-round1-promotion-pack-2026-japanese"><img alt="x"></a>
<a href="/product/one-piece-round1-promotion-pack-2026-japanese">ROUND1 Promotion Pack 2026 (Japanese)</a><span>R 599,00</span><button>Quick Add</button></div>
<div class="card"><a href="/product/presale-nike-set">PRESALE Nike x ONE PIECE Promo Set</a><s>R 1 100,00</s> <b>R 900,00</b><button>Reserve Now</button></div>
<div class="card"><a href="/product/sold-thing">Sold Thing Booster Box</a><span>R 100,00</span><span>Sold out</span></div></div>"""


def test_empty_env_uses_default():
    os.environ["ORDER_ITEM"] = ""  # how GitHub passes an unset secret/variable
    assert m.env("ORDER_ITEM", "x") == "x"
    del os.environ["ORDER_ITEM"]


def test_to_float():
    assert m.to_float("R 1 199,00") == 1199.0
    assert m.to_float("R3,593.00") == 3593.0
    assert m.to_float("R3,593") == 3593.0
    assert m.to_float("R599,00") == 599.0


def test_woo():
    r = m.parse_woo(WOO, "https://x.co.za/shop/")
    a, b = r["https://x.co.za/product/op13-booster-box/"], r["https://x.co.za/product/op12-case/"]
    assert a["price"] == 2499.0 and a["available"]
    assert b["price"] == 28500.0 and not b["available"]  # sale price (min), outofstock class


def test_presta():
    r = m.parse_presta(PRESTA, "https://store.ai-fest.co.za/366-x")
    a, b = list(r.values())
    assert a["price"] == 1899.0 and a["available"]
    assert b["price"] == 1100.0 and not b["available"]


def test_generic():
    r = m.parse_generic(GENERIC, "https://cghaven.co.za/shop", r"/product/")
    assert len(r) == 3
    p1 = r["https://cghaven.co.za/product/one-piece-round1-promotion-pack-2026-japanese"]
    assert p1["price"] == 599.0 and p1["available"] and "ROUND1" in p1["title"]
    assert r["https://cghaven.co.za/product/presale-nike-set"]["price"] == 900.0
    assert not r["https://cghaven.co.za/product/sold-thing"]["available"]


def test_urls():
    assert m.shopify_feed("https://a.za/collections/op-17?sort_by=x") == "https://a.za/collections/op-17/products.json"
    assert m.shopify_feed("https://a.za/products") == "https://a.za/products.json"
    assert m.page_url("https://a.za/shop/", 3, "woocommerce") == "https://a.za/shop/page/3/"
    assert m.page_url("https://a.za/c?x=1", 2, "prestashop") == "https://a.za/c?x=1&page=2"


def item(title, price, avail=True):
    return {"title": title, "price": price, "available": avail, "url": "u/" + title}


def test_diff_rules():
    old = {"box": item("OP13 Booster Box", 2500, False), "card": item("Luffy SP OP05-001", 900),
           "cheap": item("Zoro C OP05-002", 20)}
    new = {"box": item("OP13 Booster Box", 2500, True),                      # back in stock
           "card": item("Luffy SP OP05-001", 700),                           # >10% drop
           "cheap": item("Zoro C OP05-002", 10),                             # below SINGLES_MIN: ignored
           "newbox": item("EB05 Booster Box", 99, False),                    # new sealed, sold out: still tell me
           "newcard": item("Nami SEC OP09-100", 3000),                       # new valuable single
           "newjunk": item("Usopp C OP09-101", 10)}                          # new cheap single: ignored
    tags = {n["title"]: t for t, n in m.diff(old, new)}
    assert tags["OP13 Booster Box"] == "BACK IN STOCK"
    assert tags["Luffy SP OP05-001"].startswith("PRICE DROP")
    assert tags["EB05 Booster Box"] == "NEW (sold out)"
    assert tags["Nami SEC OP09-100"] == "NEW"
    assert "Zoro C OP05-002" not in tags and "Usopp C OP09-101" not in tags


def test_diff_eur_threshold():
    # Kai prices are EUR: a EUR 30 single (~R600) must clear the R500 threshold via fx=20
    new = {"c": item("Luffy SP OP05-001", 30)}
    assert m.diff({}, new, 500 / 20) and not m.diff({}, new, 500)


def test_sealed_only():
    alerts = [("NEW", item("One Piece Starter Deck 36: YELLOW Kid", 399.99)),                    # not wanted
              ("NEW", item("One Piece Card Game: Learn Together Deck Set (LT-01)", 1150)),         # not wanted
              ("NEW", item("One Piece Card Game: Double Pack Set 13 (DP-13)", 450)),
              ("NEW", item("[Pre-Order] One Piece OP-18 The Dominance Of God Booster Box", 4079.99)),
              ("NEW (sold out)", item("One Piece EB-05 Booster Box", 4079.99, False)),     # can't buy
              ("NEW", item("Luffy SP OP05-001", 900)),                                     # single
              ("NEW", item("One Piece Rotating Power Counters Black and White (5) pack", 189)),  # accessory
              ("BACK IN STOCK", item("One Piece Card Game: Premium Card Collection - Vol. 7", 999)),
              ("NEW", item("Nami (006) (EB03-006) - Extra Booster: One Piece Heroines Edition Foil", 10)),
              ("NEW", item("Usopp [Extra Booster: Anime 25th Collection]", 10)),
              ("NEW", item("Bell-mere — Extra Booster: One Piece Heroines Edition Vol. 2 — Common", 8)),
              ("NEW", item("Kayou One Piece Pen – Series 2 (Blind Box)", 95)),
              ("NEW", item("One Piece Japanese | [Op-17] The World's Strongest Warriors | Booster Box", 2899)),
              ("NEW", item("OP17 Booster Box (Japanese) - The World's Strongest Warriors [Pre-Order]", 3299)),
              ("NEW", item("One Piece Chinese | Romance Dawn (OPC-01) | Chinese Booster Box", 1199))]
    tags = [t for t, _ in m.sealed_only(alerts)]
    assert tags == ["BOOSTER BOX PREORDER NEW", "NEW", "BACK IN STOCK"]  # box, double pack, premium


def test_price_compare():
    k = m.product_key
    assert k("One Piece Card Game: Booster Box (OP-17) – The World's Strongest Warriors") == k(
        "[Pre-Order] One Piece OP17 Booster Box") == "booster box OP17"
    assert k("One Piece Card Game: Premium Card Collection - Live Action") == k(
        "ONE PIECE Official Premium Card Collection -Live Action Edition")
    assert k("One Piece TCG: Extra Booster Pack (EB-05)") != k("One Piece TCG: Extra Booster Box (EB-05)")
    cat = [("Geek Home", "g", "booster box OP17", 7360.0, True),
           ("Kai of Cards - preorder", "k", "booster box OP17", 3305.0, False),
           ("Knightly Gaming - sealed", "n", "booster box EB05", 4080.0, False),
           ("Armchair Generals", "a", "booster box EB05", 6500.0, True)]
    site = {"name": "Big Bang Shop"}
    rows = m.price_rows(item("OP-17 Booster Box", 6499), site, cat)
    assert [(r[0], r[1], r[2], r[4]) for r in rows] == [
        ("Big Bang Shop", 6499, True, True), ("Geek Home", 7360.0, True, False),
        ("Kai of Cards", 3305.0, False, False)]
    rows = m.price_rows(item("Extra Booster Box (EB-05)", 6999), site, cat)
    assert [r[0] for r in rows] == ["Armchair Generals", "Big Bang Shop", "Knightly Gaming"]
    assert m.price_rows(item("Double Pack Set (DP-13)", 450), site, cat)[0][0] == "Big Bang Shop"


def test_alert_wording():
    assert m.short_title("[Pre-Order] One Piece OP-18 The Dominance of God - Booster Box [Pre-Order]") == (
        "One Piece OP-18 The Dominance of God - Booster Box")
    assert m.short_title("One Piece: The Dominance of God (OP-18) - Booster Box") == (
        "The Dominance of God (OP-18) - Booster Box")
    assert m.short_title("One Piece Card Game: Premium Card Collection - Live Action") == (
        "Premium Card Collection - Live Action")
    assert m.describe("BOOSTER BOX NEW") == ("📦", "🆕 New in stock")
    assert m.describe("BOOSTER BOX PREORDER NEW") == ("📦", "🆕 New preorder")
    assert m.describe("BACK IN STOCK") == ("🎁", "🔄 Back in stock")
    assert m.describe("PRICE DROP 6999 -> 5999") == ("🎁", "📉 Price drop (was R6,999)")
    assert m.describe("BOOSTER BOX IN STOCK") == ("📦", "In stock")


PB = """<div class="grid">
<div class="card"><a href="/nz/item/N1"><img alt="x"></a><a href="/nz/item/N1">ONE PIECE CARD GAME Premium Card
Collection -Ace &amp; Sabo &amp; Luffy-</a><p>NZ$\u200c59.00 (INCL. GST)</p><span>PRE-ORDER</span></div>
<div class="card"><a href="/nz/item/N2">ONE PIECE CARD GAME Japanese 4th Anniversary Set</a><p>NZ$325.00</p>
<span>PRE-ORDER</span></div>
<div class="card"><a href="/nz/item/N3">ONE PIECE CARD GAME Special Goods Set</a><p>NZ$80.00</p>
<span>PRE-ORDER CLOSED</span></div>
<div class="card"><a href="/nz/item/G1">S.H.Figuarts SON GOKU</a><p>NZ$99.00</p><span>IN STOCK</span></div></div>"""


def test_pbandai():
    items = m.parse_pbandai(PB, "https://p-bandai.com/nz/series/onepiece-series")
    a = items["https://p-bandai.com/nz/item/N1"]
    assert a["title"] == "ONE PIECE CARD GAME Premium Card Collection -Ace & Sabo & Luffy-"
    assert a["price"] == 59.0 and a["cur"] == "NZ$" and a["preorder"] and a["available"]
    assert not items["https://p-bandai.com/nz/item/N3"]["available"]      # PRE-ORDER CLOSED
    tags = {n["title"][:40]: t for t, n in m.pbandai_alerts({}, items)}
    assert tags == {"ONE PIECE CARD GAME Premium Card Collect": "PREORDER",
                    "ONE PIECE CARD GAME Japanese 4th Anniver": "PREORDER",   # any language on Premium Bandai
                    "S.H.Figuarts SON GOKU": "IN STOCK"}                      # (pbandai() drops non-One Piece)
    assert m.pbandai_alerts(items, items) == []                                # nothing changed
    one = """<main><div>1 results FILTER (4) SORT BY Sort by Newest Release PER PAGE : 20 40</div><ul><li>
    <a href="/us/item/N9"><img alt="x"><p>ONE PIECE CARD GAME -THE DOMINANCE OF GOD- [OP-18] Booster Box</p>
    <p>US$\u200c120.00</p><span>PRE-ORDER</span><span>CHANCE TO BUY DRAWING</span></a></li></ul></main>"""
    (n,) = m.parse_pbandai(one, "https://p-bandai.com/us/series/x").values()   # page with a single result
    assert n["title"] == "ONE PIECE CARD GAME -THE DOMINANCE OF GOD- [OP-18] Booster Box"
    assert n["price"] == 120.0 and n["preorder"] and n["lottery"]


def test_other_games_filtered():
    site = {"filter": True}
    assert m.keep(site, "One Piece Card Game - [OP-18] - Booster Box -Preorder-")
    assert not m.keep(site, "Digimon Trading Card Game - Starter Deck Yukinamon [ST-26] -Preorder-")


def test_empty_shopify_feed_is_not_a_failure():
    real = m.ADAPTERS["shopify"]
    try:
        def fake(site, f):
            site["_feed_total"] = 2  # feed loaded, but both products were filtered out (other games)
            return {}
        m.ADAPTERS["shopify"] = fake
        assert m.snapshot({"name": "Kai", "platform": "shopify"}, None) == {}

        def broken(site, f):
            site["_feed_total"] = None  # feed never loaded (404 / removed page)
            return {}
        m.ADAPTERS["shopify"] = broken
        try:
            m.snapshot({"name": "Kai", "platform": "shopify"}, None)
            assert False, "a feed that never loads must count as a failure"
        except RuntimeError:
            pass
    finally:
        m.ADAPTERS["shopify"] = real


def test_available_only():
    alerts = [("NEW", item("One Piece Card Game - Starter Deck [ST-29]", 12)),
              ("NEW (sold out)", item("One Piece Card Game - [OP-18] - Booster Box", 140, False)),
              ("BACK IN STOCK", item("One Piece Card Game - Illustration Box Vol. 8", 40)),
              ("NEW", item("One Piece Card Game - [EB-04] - Booster Box", 120))]
    assert [t for t, _ in m.available_only(alerts)] == ["BOOSTER BOX NEW", "NEW", "BACK IN STOCK"]
    # diff with threshold 0 keeps cheap non-sealed items too (e.g. a playmat), as 'all' stores do
    assert m.diff({}, {"p": item("One Piece Official Playmat", 15)}, 0)


def test_kai_draft():
    os.environ.update(ORDER_NAME="A Name", ORDER_ADDRESS="1 Street, Johannesburg", ORDER_PHONE="+27 00")
    n = {"title": "One Piece Card Game - [EB-05] - Booster Box", "price": 199.95, "available": True, "url": "u"}
    subj, body = m.order_draft("EB05", [n])
    assert subj == "Preorder EB05 Case (12 boxes)"
    assert body == ("Hi Kai,\n\nI'd like to preorder 1 x EB05 Case (12 boxes).\n"
                    "Please send me a shipping quote and payment details.\n\n"
                    "A Name\n1 Street, Johannesburg\nWhatsApp: +27 00\n\nThank you!")
    for k in ("ORDER_NAME", "ORDER_ADDRESS", "ORDER_PHONE"):
        del os.environ[k]


def test_kai_orders():
    eb05 = "One Piece Card Game - EXTRA BOOSTER -ONE PIECE HEROINES EDITION Vol.2- [EB-05] - Booster Box -Preorder-"
    items = {"eb05": item(eb05, 199.95),
             "op17": item("One Piece Card Game - [OP-17] - Booster Box -Preorder-", 99.95, False),  # sold out
             "fb11": item("Dragon Ball Super Fusion World - Brightness Of Hope- [FB11] Booster Box -Preorder-", 150),
             "deck": item("One Piece Card Game - Starter Deck [ST-29] -Preorder-", 14.95),          # not a box
             "lm09": item("[LM-09] -Preorder-", 29.95),
             "jp": item("One Piece Card Game - [OP-18] - Booster Box (Japanese) -Preorder-", 90)}
    assert list(m.kai_orders(items, {})) == ["EB05"]
    assert m.kai_orders(items, {"EB05": {}}) == {}   # one alert per set, ever


def test_notify_order_section():
    os.environ.pop("SMTP_HOST", None)
    n = item("One Piece [EB-05] Booster Box", 199.95)
    assert m.notify({}, [], {"EB05": [n]}) is False   # no SMTP configured -> printed only, not "sent"


def test_discord_messages():
    sent = []

    class R:
        status_code = 200
        def raise_for_status(self): pass

    real_post, real_sleep = m.requests.post, m.time.sleep
    m.requests.post = lambda url, json, timeout: sent.append(json["content"]) or R()
    m.time.sleep = lambda s: None
    os.environ["DISCORD_WEBHOOK"] = "https://discord.example/hook"
    try:
        n = item("One Piece [EB-05] Booster Box", 165.25)
        site = {"name": "Kai of Cards - preorder", "cur": "EUR "}
        assert m.notify({"k": (site, [("NEW", n)])}, [], {"EB05": [n]}) is True
    finally:
        m.requests.post, m.time.sleep = real_post, real_sleep
        del os.environ["DISCORD_WEBHOOK"]
    assert "ORDER NOW: Kai EB05" in sent[0] and "wa.me/" in sent[0] and "1 x EB05 Case" in sent[0]
    assert "### 🎁" in sent[1] and "[EUR 165.25]" not in sent[1]
    assert all(len(c) <= 2000 for c in sent)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
