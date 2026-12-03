"""
Flask CLI commands.

    flask seed      Create roles, categories, demo users and demo products

Demo accounts (development only):
    admin@rently.test     / admin12345      ADMIN
    seller1@rently.test   / demo12345       SELLER
    seller2@rently.test   / demo12345       SELLER
    renter1@rently.test   / demo12345       CUSTOMER
    renter2@rently.test   / demo12345       CUSTOMER
"""
import os

import click
from flask.cli import with_appcontext

from app.extensions import db
from app.models import (
    Category,
    Product,
    ProductImage,
    Review,
    Role,
    User,
)
from app.services.auth_service import ensure_roles

DEMO_PASSWORD = "demo12345"
ADMIN_PASSWORD = "admin12345"

CATEGORIES = [
    ("Laptops & Computers", "laptops-computers", "laptop"),
    ("Cameras & Photography", "cameras-photography", "camera"),
    ("Gaming Consoles", "gaming-consoles", "controller"),
    ("Furniture", "furniture", "lamp"),
    ("Electronics", "electronics", "plug"),
    ("Sports Equipment", "sports-equipment", "bicycle"),
    ("Tools & Machinery", "tools-machinery", "tools"),
    ("Musical Instruments", "musical-instruments", "music-note-beamed"),
]

USERS = [
    # (name, username, email, password, role, city)
    ("Platform Admin", "admin", "admin@rently.test", ADMIN_PASSWORD, Role.ADMIN, "New Delhi"),
    ("GearHub Rentals", "seller1", "seller1@rently.test", DEMO_PASSWORD, Role.SELLER, "Mumbai"),
    ("Urban Supply Co.", "seller2", "seller2@rently.test", DEMO_PASSWORD, Role.SELLER, "Bengaluru"),
    ("Maya Rivera", "renter1", "renter1@rently.test", DEMO_PASSWORD, Role.CUSTOMER, "Hyderabad"),
    ("David Kim", "renter2", "renter2@rently.test", DEMO_PASSWORD, Role.CUSTOMER, "Jaipur"),
]

# (slug, title, category_slug, seller_no, city, daily, weekly, monthly,
#  deposit, min_days, max_days, views, description)
# Prices in ₹/day — realistic Indian rental-market rates. Constraints:
# weekly < 7 x daily, monthly < 4 x weekly (enforced by DB CHECKs too).
PRODUCTS = [
    ("macbook-pro-14", "MacBook Pro 14-inch (M3)", "laptops-computers", 1,
     "Mumbai", 1200, 7000, 22000, 15000, 1, 30, 412,
     "Apple MacBook Pro 14\" with M3 chip, 16GB RAM and 512GB SSD. Ideal for "
     "developers, video editing and heavy multitasking. Comes with charger and sleeve."),
    ("dell-xps-15", "Dell XPS 15 Creator", "laptops-computers", 1,
     "Bengaluru", 900, 5500, 17000, 10000, 1, 45, 268,
     "Dell XPS 15 with Core i7, 32GB RAM and a stunning 4K OLED display. A "
     "workhorse for designers and remote work sprints."),
    ("sony-a7-iii-kit", "Sony A7 III Kit", "cameras-photography", 1,
     "Jaipur", 1500, 9000, 28000, 25000, 2, 30, 531,
     "Full-frame mirrorless camera with 28-70mm kit lens, 3 batteries, 128GB "
     "card and hard case. Wedding, travel and street photography ready."),
    ("canon-eos-r6", "Canon EOS R6 + 24-105mm", "cameras-photography", 2,
     "Pune", 1400, 8400, 26000, 20000, 2, 21, 377,
     "Canon EOS R6 body with 24-105mm f/4-7.1 lens, perfect for events and "
     "wildlife. Includes strap, charger and padded bag."),
    ("playstation-5", "PlayStation 5 Slim", "gaming-consoles", 1,
     "Hyderabad", 500, 3000, 9500, 8000, 1, 30, 624,
     "PS5 Slim disc edition with one DualSense controller and HDMI cable. "
     "Great for parties, weekend sessions or trying before you buy."),
    ("nintendo-switch-oled", "Nintendo Switch OLED", "gaming-consoles", 2,
     "Chennai", 350, 2100, 6500, 5000, 1, 45, 489,
     "Switch OLED with dock, two Joy-Cons and a carrying case. Family trips "
     "and couch multiplayer sorted."),
    ("office-chair-ergo", "Ergonomic Office Chair", "furniture", 2,
     "New Delhi", 200, 1200, 3500, 2000, 7, 90, 156,
     "Fully adjustable ergonomic chair with lumbar support, breathable mesh "
     "and headrest. Perfect for temporary home-office setups."),
    ("three-seater-sofa", "3-Seater Fabric Sofa", "furniture", 2,
     "Kolkata", 400, 2400, 7500, 5000, 7, 120, 143,
     "Modern grey three-seater sofa, easy to assemble and clean. Moving "
     "between apartments or hosting guests for a few weeks."),
    ("iphone-14-pro", "iPhone 14 Pro 256GB", "electronics", 1,
     "Mumbai", 400, 2400, 7500, 15000, 1, 30, 358,
     "Unlocked iPhone 14 Pro with case and MagSafe charger. Great as a "
     "backup phone or to test the iOS ecosystem before buying."),
    ("ipad-air-5", "iPad Air 5 + Magic Keyboard", "electronics", 1,
     "Noida", 350, 2100, 6500, 8000, 1, 45, 247,
     "iPad Air 5 with Magic Keyboard and Apple Pencil. Note-taking, drawing "
     "or a light travel laptop replacement."),
    ("mountain-bike-29", "Mountain Bike 29-inch", "sports-equipment", 2,
     "Dehradun", 350, 2100, 6500, 3000, 1, 21, 302,
     "Aluminium 29\" mountain bike with hydraulic disc gears, size L. Trail "
     "ready, tuned and cleaned before every rental."),
    ("camping-tent-4p", "4-Person Camping Tent", "sports-equipment", 2,
     "Rishikesh", 300, 1800, 5500, 1500, 2, 30, 189,
     "Waterproof four-person tent with poles, stakes and carry bag. Sets up "
     "in under 10 minutes — festivals and weekends covered."),
    ("bosch-drill-set", "Cordless Drill Set", "tools-machinery", 1,
     "Pune", 150, 900, 2800, 1500, 1, 30, 221,
     "Bosch cordless drill with two batteries, charger and a 40-piece bit "
     "set. Flat-pack assembly and light renovation jobs."),
    ("angle-grinder", "Angle Grinder 125mm", "tools-machinery", 2,
     "Ahmedabad", 120, 700, 2200, 1000, 1, 21, 134,
     "125mm angle grinder with cutting and grinding discs plus safety "
     "guard. Metalwork and tile cutting, eye protection included."),
    ("fender-stratocaster", "Fender Stratocaster", "musical-instruments", 1,
     "Kochi", 700, 4200, 13000, 8000, 2, 45, 276,
     "Classic Fender Stratocaster in sunburst with gig bag and cable. "
     "Recordings, gigs or a week of trying one before buying."),
    ("yamaha-psr-keyboard", "Yamaha 61-Key Keyboard", "musical-instruments", 2,
     "Indore", 300, 1800, 5500, 3000, 1, 60, 167,
     "Yamaha 61-key portable keyboard with stand, power supply and "
     "sustain pedal. Lessons, practice and small performances."),
]

# (product_slug, reviewer_username, rating, comment)
REVIEWS = [
    ("sony-a7-iii-kit", "renter1", 5,
     "Immaculate condition and the case had everything labelled. Booking was approved in 10 minutes."),
    ("macbook-pro-14", "renter2", 5,
     "Worked flawlessly for a two-week project. Owner even included the original charger and a sleeve."),
    ("playstation-5", "renter1", 4,
     "Great fun for the weekend. Pickup took a little longer than expected but the console was perfect."),
    ("mountain-bike-29", "renter2", 5,
     "Trail-ready and comfortable. Would rent again on my next trip to Dehradun."),
    ("three-seater-sofa", "renter1", 4,
     "Exactly as described. Delivery would make it five stars, but the sofa itself was spotless."),
    ("fender-stratocaster", "renter2", 5,
     "Beautiful guitar, set up perfectly. The owner clearly cares about his gear."),
]


def _seed_categories() -> dict[str, Category]:
    by_slug = {}
    for name, slug, icon in CATEGORIES:
        cat = Category.query.filter_by(slug=slug).first()
        if cat is None:
            cat = Category(name=name, slug=slug, icon=icon)
            db.session.add(cat)
        by_slug[slug] = cat
    db.session.commit()
    return by_slug


def _seed_users() -> dict[str, User]:
    by_username = {}
    for full_name, username, email, password, role_name, city in USERS:
        user = User.query.filter_by(username=username).first()
        if user is None:
            user = User(
                full_name=full_name,
                username=username,
                email=email,
                location=city,
                role_id=Role.query.filter_by(name=role_name).first().id,
                is_active=True,
                is_verified=True,
            )
            user.set_password(password)
            db.session.add(user)
        else:
            user.location = city
        by_username[username] = user
    db.session.commit()
    return by_username


def _seed_products(cats: dict[str, Category], users: dict[str, User]) -> dict[str, Product]:
    by_slug = {}
    for (slug, title, cat_slug, seller_no, city, daily, weekly, monthly,
         deposit, min_d, max_d, views, description) in PRODUCTS:
        product = Product.query.filter_by(slug=slug).first()
        if product is None:
            seller = users[f"seller{seller_no}"]
            product = Product(
                title=title,
                slug=slug,
                description=description,
                location=city,
                daily_price=daily,
                weekly_price=weekly,
                monthly_price=monthly,
                security_deposit=deposit,
                min_rental_days=min_d,
                max_rental_days=max_d,
                views_count=views,
                is_active=True,
                approval_status=Product.APPROVED,
                seller_id=seller.id,
                category_id=cats[cat_slug].id,
            )
            db.session.add(product)
            db.session.flush()  # get the id for the image row
            db.session.add(
                ProductImage(
                    product_id=product.id,
                    filename=f"seed/{slug}.jpg",
                    sort_order=0,
                    is_primary=True,
                )
            )
        else:
            product.location = city
        by_slug[slug] = product
    db.session.commit()
    return by_slug


def _seed_reviews(products: dict[str, Product], users: dict[str, User]) -> None:
    for slug, username, rating, comment in REVIEWS:
        reviewer = users[username]
        exists = Review.query.filter_by(
            product_id=products[slug].id, reviewer_id=reviewer.id
        ).first()
        if exists is None:
            db.session.add(
                Review(
                    product_id=products[slug].id,
                    reviewer_id=reviewer.id,
                    rating=rating,
                    comment=comment,
                )
            )
    db.session.commit()


@click.command("seed")
@with_appcontext
def seed_command():
    """Create roles, categories, demo users, products and reviews.

    Set SEED_DEMO_USERS=0 to seed ONLY roles and categories — useful for
    a hardened production instance that must not ship accounts with
    known passwords (the demo needs the accounts, so this is opt-out).
    """
    ensure_roles()
    cats = _seed_categories()
    if os.environ.get("SEED_DEMO_USERS", "1").strip().lower() in (
        "0", "false", "no",
    ):
        click.echo(
            f"Seeded: {len(cats)} categories "
            "(SEED_DEMO_USERS=0 — no demo users/products created)."
        )
        return
    users = _seed_users()
    products = _seed_products(cats, users)
    _seed_reviews(products, users)

    click.echo(
        f"Seeded: {len(cats)} categories, {len(users)} users, "
        f"{len(products)} products, {len(REVIEWS)} reviews."
    )
    click.echo("Demo logins: admin@rently.test/admin12345, "
               "seller1@rently.test/demo12345, renter1@rently.test/demo12345")


def register_commands(app) -> None:
    app.cli.add_command(seed_command)
