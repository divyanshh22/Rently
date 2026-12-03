"""One-off: update existing dev-DB products to the new INR seed prices.

The seed command only sets `location` for rows that already exist, so the
old USD-style prices live in the dev database. This syncs them.

Run:  python scripts/sync_seed_prices.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import create_app  # noqa: E402
from app.commands import PRODUCTS  # noqa: E402
from app.extensions import db  # noqa: E402
from app.models import Product  # noqa: E402


def main() -> None:
    app = create_app()
    updated = skipped = 0
    with app.app_context():
        for (slug, _title, _cat, _s, _city, daily, weekly, monthly,
             deposit, _min_d, _max_d, _views, _desc) in PRODUCTS:
            p = Product.query.filter_by(slug=slug).first()
            if p is None:
                print(f"  {slug}: not in DB, skipped")
                skipped += 1
                continue
            before = (p.daily_price, p.weekly_price, p.monthly_price, p.security_deposit)
            after = (daily, weekly, monthly, deposit)
            if before != after:
                p.daily_price, p.weekly_price, p.monthly_price, p.security_deposit = after
                updated += 1
                print(f"  {slug}: {tuple(map(str, before))} -> {after}")
            else:
                skipped += 1
        db.session.commit()
    print(f"Updated {updated}, already-current {skipped}, missing {0}")


if __name__ == "__main__":
    main()
