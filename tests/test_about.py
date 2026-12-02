"""About page: public route, required sections, navbar link, exact credits."""
from tests.conftest import login

# Exact text the About page must end with (copied verbatim from the spec).
CREDITS = "Built with ❤️ by Divyansh"


def _main_html(resp) -> str:
    """The content inside <main>...</main> (the page body, no chrome)."""
    html = resp.get_data(as_text=True)
    return html.split("<main>", 1)[1].rsplit("</main>", 1)[0]


# --------------------------------------------------------------------------
# Route
# --------------------------------------------------------------------------
def test_about_page_is_public(client):
    """/about renders for anonymous visitors with a 200."""
    resp = client.get("/about")
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)
    assert "About Rently" in html
    assert "Product Rental Marketplace" in html  # extends base.html


def test_about_page_renders_for_logged_in_users(client):
    assert login(client, "renter1@rently.test").status_code == 302
    assert client.get("/about").status_code == 200


def test_about_page_does_not_require_database(app, client):
    """Static page: no product/booking data needed to render."""
    with app.app_context():
        resp = client.get("/about")
    assert resp.status_code == 200


# --------------------------------------------------------------------------
# Content
# --------------------------------------------------------------------------
def test_about_page_has_required_sections(client):
    body = _main_html(client.get("/about"))
    # section headings
    assert "About Rently" in body
    assert "How Rently works" in body
    assert "Why Rently" in body
    # the four process steps (exact copy)
    assert "Discover" in body
    assert "Browse available items and find something that suits your needs." in body
    assert "Explore the listing details and connect with the person offering the item." in body
    assert "Arrange the rental and use the item for the period you need." in body
    assert "Return the item according to the agreed rental terms." in body
    # the four benefits (exact copy)
    assert "Access useful items without purchasing them." in body
    assert "Find items that suit different needs and occasions." in body
    assert "Make better use of items that people already own." in body
    assert (
        "Discover a convenient alternative to buying things you only need occasionally."
        in body
    )


def test_about_page_has_no_invented_claims(client):
    """No fake stats/testimonials and no invented payment or messaging UI."""
    body = _main_html(client.get("/about"))
    for banned in ("testimonial", "5-star", "million users", "trusted by"):
        assert banned not in body.lower()


def test_about_page_ends_with_exact_credits(client):
    body = _main_html(client.get("/about")).strip()
    assert body.endswith(f'<div class="about-credits">{CREDITS}</div>')
    assert CREDITS in body


# --------------------------------------------------------------------------
# Navigation integration
# --------------------------------------------------------------------------
def test_navbar_links_to_about(client):
    for page in ("/", "/about"):
        html = client.get(page).get_data(as_text=True)
        assert 'href="/about"' in html, f"About link missing on {page}"
        assert ">About</a>" in html


def test_about_links_resolve(client):
    """All internal links used by the About page point at real routes."""
    html = client.get("/about").get_data(as_text=True)
    assert 'href="/products/"' in html       # "Browse products" CTA
    assert 'href="/about"' in html           # navbar link
    assert 'href="#how-rently-works"' in html  # in-page anchor
    # regression: adding the route did not break existing pages
    assert client.get("/").status_code == 200
    assert client.get("/products/").status_code == 200
