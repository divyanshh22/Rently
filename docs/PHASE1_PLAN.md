# PHASE 1 — PROJECT PLANNING (Approved)
> Product Rental Marketplace — Flask + MySQL. This document is the
> agreed architecture & schema baseline. Changes require approval.

## 1. Architecture
Layered architecture on Flask Application Factory:

- **Presentation:** Jinja2 + Bootstrap 5 + Bootstrap Icons + vanilla JS
- **Web layer:** thin route handlers in blueprints
  (`main, auth, products, bookings, customer, seller, admin, payments`)
- **Service layer:** all business logic
  (`booking_service, pricing_service, availability_service, payment_service, auth_service, report_service`)
- **Data layer:** SQLAlchemy models + Flask-Migrate (MySQL 8, utf8mb4)

Rules: routes never hold business logic; services own transactions
(`SELECT ... FOR UPDATE` for bookings); authorization via
`@roles_required` decorators + Flask-Login loader; secrets only via env vars.

## 2. Database schema (14 tables)
| Table | Purpose | Key constraints |
|---|---|---|
| roles | ADMIN / SELLER / CUSTOMER | unique name |
| users | accounts | unique username, email; FK role RESTRICT; index(role_id, is_active) |
| password_reset_tokens | forgot-password | unique token_hash, expiry, single-use |
| categories | listings categories | unique name/slug; self-FK parent |
| products | rental listings | CHECK prices>0, deposit>=0; unique slug; indexes for browse query |
| product_images | galleries | FK CASCADE; unique(product_id, sort_order) |
| product_blocked_dates | owner-blocked days | unique(product_id, blocked_date) |
| rental_bookings | core bookings | CHECK end>=start; snapshot prices; unique reference; index(product,start,end) |
| booking_status_history | audit trail | FK CASCADE; changed_by SET NULL |
| payments | rental/deposit payments | CHECK amount>0; unique transaction_ref; unique(booking_id, payment_type) |
| refunds | refund tracking | CHECK amount>0; FK CASCADE from payments |
| wishlist | users *-* products | unique(user_id, product_id) |
| reviews | ratings | CHECK 1..5; unique(booking_id, reviewer_id) |
| complaints | reports | status CHECK |

Money = DECIMAL(12,2); rental dates = DATE; timestamps = DATETIME (UTC, naive).

## 3. Key relationships
roles 1-* users; users 1-* products; users 1-* bookings (renter);
categories 1-* products (self-ref for subcategories); products 1-* images /
blocked_dates / bookings / reviews; users *-* products via wishlist;
bookings 1-* history/payments/refunds; payments 1-* refunds.

## 4. Booking status lifecycle
```
PENDING → APPROVED → ACTIVE → COMPLETED
   │          │
   ├→ REJECTED└→ CANCELLED (refund)
   └→ CANCELLED
```
Every transition writes booking_status_history (timestamp + actor).

## 5. Double-booking prevention (3 defenses)
1. Overlap query: blocking statuses (PENDING/APPROVED/ACTIVE) with
   `start_date <= new_end AND end_date >= new_start`
2. `SELECT product FOR UPDATE` inside one transaction (serializes concurrency)
3. DB CHECK `end_date >= start_date`
REJECTED/CANCELLED/COMPLETED do not block the calendar.

## 6. Pricing algorithm (pricing_service, pure function)
Split duration into full months → full weeks → remaining days;
price = months×monthly + weeks×weekly + days×daily (fallback daily×7/×30);
total = rental + additional charges + refundable deposit.
Rates are SNAPSHOT onto the booking at creation time.

## 7. Payment rule
Payment = SUCCESS only after server-side verification; unique
transaction_ref prevents double recording; never fake success.

## 8. Development roadmap
1. Planning ✅  2. Setup ✅  3. Auth  4. Products  5. Rentals
6. Dashboards  7. Extras (wishlist/reviews/payments/PDF/reports)
8. Testing  9. Deployment

## 9. UI design system (preview, Phase 4)
Palette: ink #111827, surface #F7F8FA, accent #4F46E5; Inter type scale
12/14/16/20/24/32; 4px spacing base; Bootstrap Icons only (no emoji);
homepage + product listing shown for review BEFORE any other page.
