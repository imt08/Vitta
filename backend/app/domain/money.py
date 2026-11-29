from decimal import Decimal, InvalidOperation


def rupees_to_paise(value: Decimal | int | str) -> int:
    """Convert an exact rupee value to paise without accepting binary floats."""
    if isinstance(value, bool) or isinstance(value, float):
        raise TypeError("money must be provided as Decimal, int, or string")

    try:
        rupees = Decimal(value)
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"invalid rupee value: {value!r}") from exc

    paise = rupees * 100
    if paise != paise.to_integral_value():
        raise ValueError("money cannot have precision smaller than one paise")
    return int(paise)


def format_inr(paise: int, *, compact: bool = False) -> str:
    """Format paise using Indian digit grouping. `compact` drops a zero paise part (₹35,000)."""
    if isinstance(paise, bool) or not isinstance(paise, int):
        raise TypeError("paise must be an integer")

    sign = "-" if paise < 0 else ""
    absolute = abs(paise)
    rupees, remainder = divmod(absolute, 100)
    digits = str(rupees)

    if len(digits) > 3:
        tail = digits[-3:]
        head = digits[:-3]
        groups: list[str] = []
        while head:
            groups.append(head[-2:])
            head = head[:-2]
        grouped = ",".join(reversed(groups)) + "," + tail
    else:
        grouped = digits

    if compact and remainder == 0:
        return f"{sign}₹{grouped}"
    return f"{sign}₹{grouped}.{remainder:02d}"


def format_inr_whole(paise: int) -> str:
    """Whole rupees for sentences and headlines: ₹4,275, not ₹4,274.67."""
    return format_inr(round(paise / 100) * 100, compact=True)
