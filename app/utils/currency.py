from decimal import Decimal, ROUND_HALF_UP


def format_inr(value, places: int = 2) -> str:
    """Format an amount with the INR symbol and Indian digit grouping."""
    amount = Decimal(str(value)).quantize(
        Decimal(1).scaleb(-places),
        rounding=ROUND_HALF_UP,
    )
    formatted = f"{abs(amount):.{places}f}"
    whole, separator, fraction = formatted.partition(".")

    if len(whole) > 3:
        last_group = whole[-3:]
        prefix = whole[:-3]
        groups = []
        while prefix:
            groups.append(prefix[-2:])
            prefix = prefix[:-2]
        whole = f"{','.join(reversed(groups))},{last_group}"

    sign = "-" if amount < 0 else ""
    decimals = f".{fraction}" if separator else ""
    return f"{sign}₹{whole}{decimals}"
