"""What each source says about a transaction, in the shape real Indian banks use.

Sample data stands in for the output of a future processing pipeline, so every transaction
carries the raw text it would have been built from: a bank or card statement line, the bank's
SMS, and for UPI payments the payment app's notification. The formats follow the styles of
HDFC, ICICI, SBI and Kotak savings accounts and HDFC, ICICI, SBI Card and Amex credit cards
(narration layouts, SMS wording, sender IDs). Numbers, names and references are made up.

Nothing here decides *what* happened; the generator does that. This only renders it.
"""

import hashlib
from dataclasses import dataclass
from datetime import datetime

from app.domain.clock import IST
from app.domain.enums import SourceKind, TransactionChannel
from app.seed.catalog import MerchantEntry

# Bank of each UPI handle, for the IFSC-style code banks print in narrations.
_HANDLE_BANK = {
    "icici": "ICIC",
    "okicici": "ICIC",
    "hdfcbank": "HDFC",
    "okhdfcbank": "HDFC",
    "axisbank": "UTIB",
    "okaxis": "UTIB",
    "ybl": "YESB",
    "sbi": "SBIN",
    "oksbi": "SBIN",
    "apl": "UTIB",
}
_PAYER_IFSC = ("CITI0000002", "HSBC0400002", "SCBL0036001", "UTIB0000004", "ICIC0000104")

BANK_NAMES = {"HDFC": "HDFC Bank", "ICICI": "ICICI Bank", "SBI": "SBI", "KOTAK": "Kotak Bank"}
CARD_ISSUERS = {"HDFC_CARD": "HDFC", "ICICI_CARD": "ICICI", "SBI_CARD": "SBI CARD", "AMEX": "AMEX"}
ISSUER_NAMES = {"HDFC_CARD": "HDFC", "ICICI_CARD": "ICICI", "SBI_CARD": "SBI Card", "AMEX": "Amex"}
SMS_SENDERS = {
    "HDFC": "AD-HDFCBK",
    "ICICI": "VK-ICICIT",
    "SBI": "AD-SBIINB",
    "KOTAK": "VM-KOTAKB",
    "HDFC_CARD": "AD-HDFCBK",
    "ICICI_CARD": "VK-ICICIT",
    "SBI_CARD": "AD-SBICRD",
    "AMEX": "AX-AMEXIN",
}
UPI_SMS_SENDERS = {"SBI": "VM-SBIUPI"}


@dataclass(frozen=True)
class Rendered:
    kind: SourceKind
    sender: str | None
    text: str


@dataclass(frozen=True)
class TxContext:
    institution: str  # a key of BANK_NAMES or CARD_ISSUERS
    account_mask: str
    amount_paise: int  # positive; direction is `is_credit`
    is_credit: bool
    occurred_at: datetime
    channel: TransactionChannel
    merchant: MerchantEntry | None
    reference: str
    note: str | None = None
    # Card bill payments: the card being paid, e.g. ("HDFC_CARD", "4417").
    paid_card: tuple[str, str] | None = None
    upi_app: str = "Google Pay"


def _rupees(paise: int, commas: bool = True) -> str:
    rupees, rest = divmod(paise, 100)
    whole = f"{rupees:,}" if commas else str(rupees)
    return f"{whole}.{rest:02d}"


def _local(moment: datetime) -> datetime:
    return moment.astimezone(IST)


def _ifsc_for(vpa: str | None) -> str:
    handle = (vpa or "").rsplit("@", 1)[-1]
    return f"{_HANDLE_BANK.get(handle, 'UTIB')}0000{abs(hash_int(handle)) % 900 + 100}"


def hash_int(text: str) -> int:
    return int.from_bytes(hashlib.sha256(text.encode("utf-8")).digest()[:6], "big")


def _payer_ifsc(name: str) -> str:
    return _PAYER_IFSC[hash_int(name) % len(_PAYER_IFSC)]


def _name(ctx: TxContext) -> str:
    return ctx.merchant.display_name if ctx.merchant else "SELF"


def _note(ctx: TxContext, default: str) -> str:
    return (ctx.note or (ctx.merchant.note if ctx.merchant else None) or default).upper()


def _card_number(institution: str, mask: str) -> str:
    return ("XXXXXXXXXXX" if institution == "AMEX" else "XXXXXXXXXXXX") + mask


# ---------------------------------------------------------------- bank statement narrations


def bank_statement_line(ctx: TxContext) -> str:
    bank, name, ref = ctx.institution, _name(ctx), ctx.reference
    vpa = ctx.merchant.vpa if ctx.merchant else None
    month = _local(ctx.occurred_at).strftime("%b").upper()
    if ctx.channel == TransactionChannel.INTERNAL and ctx.paid_card:
        issuer = CARD_ISSUERS[ctx.paid_card[0]]
        card = _card_number(ctx.paid_card[0], ctx.paid_card[1])
        return {
            "HDFC": f"IB BILLPAY DR-{issuer}-{card}-{ref}",
            "ICICI": f"BIL/ONL/{ref}/{issuer} CREDIT CARD/{card}",
            "SBI": f"TO TRANSFER-INB {issuer} CARD PAYMENT {card}--",
            "KOTAK": f"MB:CC PAYMENT {issuer} {card}",
        }[bank]
    if ctx.channel == TransactionChannel.UPI:
        ifsc = _ifsc_for(vpa)
        direction = "CR" if ctx.is_credit else "DR"
        note = _note(ctx, "PAYMENT FROM PHONE" if not ctx.is_credit else "UPI")
        return {
            "HDFC": f"UPI-{name}-{vpa}-{ifsc}-{ref}-{note}",
            "ICICI": f"UPI/{ref}/{note.title()}/{vpa}/{BANK_NAMES['ICICI']}",
            "SBI": f"{'BY' if ctx.is_credit else 'TO'} TRANSFER-UPI/{direction}/{ref}/"
            f"{name[:20]}/{ifsc[:4]}/{vpa}/{note.title()}--",
            "KOTAK": f"UPI/{name}/{ref}/{note.title()}",
        }[bank]
    if ctx.channel == TransactionChannel.NEFT:
        if ctx.is_credit:
            ifsc = _payer_ifsc(name)
            note = _note(ctx, "NEFT")
            return {
                "HDFC": f"NEFT CR-{ifsc}-{name}-{note} {month}-{ref}",
                "ICICI": f"NEFT-{ref}-{name}-{note} {month}-{ifsc}",
                "SBI": f"BY TRANSFER-NEFT*{ifsc}*{ref}*{name}--",
                "KOTAK": f"NEFT {ref} {name}",
            }[bank]
        return {
            "HDFC": f"NEFT DR-{_payer_ifsc(name)}-{name}-NETBANK-{ref}-{_note(ctx, 'NEFT')}",
            "ICICI": f"NEFT-{ref}-{name}-{_note(ctx, 'NEFT')}",
            "SBI": f"TO TRANSFER-NEFT*{ref}*{name}--",
            "KOTAK": f"NEFT {ref} {name}",
        }[bank]
    if ctx.channel == TransactionChannel.IMPS:
        note = _note(ctx, "IMPS")
        return {
            "HDFC": f"IMPS-{ref}-{name}-{_payer_ifsc(name)[:4]}-XXXXXXXX{ref[-4:]}-{note}",
            "ICICI": f"MMT/IMPS/{ref}/{note.title()}/{name}/{_payer_ifsc(name)[:4]}",
            "SBI": f"{'BY' if ctx.is_credit else 'TO'} TRANSFER-IMPS/{ref}/{name}/{note}--",
            "KOTAK": f"IMPS-{ref}-{name}-{note}",
        }[bank]
    if ctx.channel == TransactionChannel.NACH:
        return {
            "HDFC": f"ACH D- {name}-{ref}",
            "ICICI": f"ACH/{name}/{ref}",
            "SBI": f"DEBIT-ACHDr {ref[:8]} {name}",
            "KOTAK": f"NACH-DR-{name}-{ref}",
        }[bank]
    if ctx.channel == TransactionChannel.BBPS:
        return {
            "HDFC": f"BBPS-{ref}-{name}",
            "ICICI": f"BIL/BPAY/{ref}/{name}",
            "SBI": f"TO TRANSFER-BBPS/{ref}/{name}--",
            "KOTAK": f"BBPS-{name}-{ref}",
        }[bank]
    return f"{name} {ref}"


# ---------------------------------------------------------------- card statement lines


def card_statement_line(ctx: TxContext) -> str:
    if ctx.channel == TransactionChannel.INTERNAL:
        return {
            "HDFC_CARD": "CC PAYMENT RECEIVED - THANK YOU",
            "ICICI_CARD": "BBPS PAYMENT RECEIVED",
            "SBI_CARD": "PAYMENT RECEIVED 000PAYMENT",
            "AMEX": "PAYMENT RECEIVED. THANK YOU",
        }[ctx.institution]
    if ctx.channel == TransactionChannel.CARD_CHARGES:
        return ctx.note or "FINANCE CHARGES"
    descriptor = (ctx.merchant.card_descriptor if ctx.merchant else None) or f"{_name(ctx)} IN"
    return descriptor


# ---------------------------------------------------------------- SMS


def _bank_sms(ctx: TxContext) -> str | None:
    bank, mask, ref = ctx.institution, ctx.account_mask, ctx.reference
    amount = _rupees(ctx.amount_paise)
    local = _local(ctx.occurred_at)
    d_slash, d_mon, d_dash = (
        local.strftime("%d/%m/%y"),
        local.strftime("%d-%b-%y"),
        local.strftime("%d-%m-%y"),
    )
    name = _name(ctx)
    vpa = ctx.merchant.vpa if ctx.merchant else None
    channel = ctx.channel

    if channel == TransactionChannel.UPI:
        if ctx.is_credit:
            return {
                "HDFC": f"Received Rs.{amount} in your HDFC Bank A/c *{mask} from {vpa} on "
                f"{d_slash} Ref {ref}. Not you? Call 18002586161",
                "ICICI": f"Dear Customer, Acct XX{mask} is credited with Rs {amount} on {d_mon} "
                f"from {name}. UPI:{ref}-ICICI Bank.",
                "SBI": f"Dear SBI UPI User, ur A/cX{mask} credited by Rs{amount} on "
                f"{local.strftime('%d%b%y')} by (Ref no {ref})",
                "KOTAK": f"Received Rs.{amount} in your Kotak Bank AC X{mask} from {vpa} on "
                f"{d_dash}.UPI Ref:{ref}.",
            }[bank]
        return {
            "HDFC": f"Sent Rs.{amount}\nFrom HDFC Bank A/C *{mask}\nTo {name}\nOn {d_slash}\n"
            f"Ref {ref}\nNot You?\nCall 18002586161/SMS BLOCK UPI to 7308080808",
            "ICICI": f"ICICI Bank Acct XX{mask} debited for Rs {amount} on {d_mon}; {name} "
            f"credited. UPI:{ref}. Call 18002662 for dispute. SMS BLOCK {mask} to 9215676766.",
            "SBI": f"Dear UPI user A/C X{mask} debited by {amount} on date "
            f"{local.strftime('%d%b%y')} trf to {name} Refno {ref}. If not u? call 1800111109. "
            "-SBI",
            "KOTAK": f"Sent Rs.{amount} from Kotak Bank AC X{mask} to {vpa} on {d_dash}.UPI Ref "
            f"{ref}. Not you, https://kotak.com/KBANKT/Fraud",
        }[bank]

    if ctx.is_credit:
        label = channel.value.upper()
        return {
            "HDFC": f"Update! INR {amount} deposited in HDFC Bank A/c XX{mask} on "
            f"{d_mon.upper()} for {label} Cr-{_payer_ifsc(name)}-{name}-{_note(ctx, label)}.",
            "ICICI": f"ICICI Bank Account XX{mask} credited:Rs. {amount} on {d_mon}. Info "
            f"{label}-{ref}-{name}.",
            "SBI": f"Dear Customer, Your A/C X{mask} has been credited with INR {amount} on "
            f"{d_dash} by {label}/{name}. -SBI",
            "KOTAK": f"Rs.{amount} credited to Kotak Bank AC X{mask} on {d_dash} by {label} from "
            f"{name}. Ref {ref}.",
        }[bank]

    if channel == TransactionChannel.INTERNAL and ctx.paid_card:
        what = f"credit card XX{ctx.paid_card[1]} bill payment"
    elif channel == TransactionChannel.NACH:
        what = f"ACH D- {name}"
    elif channel == TransactionChannel.BBPS:
        what = f"{name} via BBPS"
    else:
        what = f"{channel.value.upper()} to {name}"
    return {
        "HDFC": f"Alert! INR {amount} debited from HDFC Bank A/c XX{mask} on {d_mon.upper()} "
        f"towards {what}. Ref {ref}. Not you? Call 18002586161",
        "ICICI": f"ICICI Bank Acct XX{mask} debited for Rs {amount} on {d_mon} towards {what}. "
        f"Ref {ref}. Call 18002662 for dispute.",
        "SBI": f"Dear Customer, Your A/C X{mask} has been debited by INR {amount} on {d_dash} "
        f"towards {what}. Ref {ref}. -SBI",
        "KOTAK": f"Rs.{amount} debited from Kotak Bank AC X{mask} on {d_dash} towards {what}. "
        f"Ref {ref}.",
    }[bank]


def _card_sms(ctx: TxContext) -> str | None:
    if ctx.channel == TransactionChannel.CARD_CHARGES:
        return None  # charges only appear on the statement
    issuer, mask = ctx.institution, ctx.account_mask
    amount = _rupees(ctx.amount_paise)
    local = _local(ctx.occurred_at)
    if ctx.channel == TransactionChannel.INTERNAL:
        return {
            "HDFC_CARD": f"Payment of Rs.{amount} received for your HDFC Bank Credit Card ending "
            f"{mask} on {local.strftime('%d/%m/%y')}. Thank you.",
            "ICICI_CARD": f"Dear Customer, payment of INR {amount} has been received towards "
            f"your ICICI Bank Credit Card XX{mask} on {local.strftime('%d-%b-%y')}.",
            "SBI_CARD": f"We have received payment of Rs.{amount} towards your SBI Credit Card "
            f"ending {mask} on {local.strftime('%d/%m/%y')}. Thank you.",
            "AMEX": f"We have received your payment of INR {amount} on your AMEX card ** {mask} "
            f"on {local.strftime('%d %B, %Y')}. Thank you.",
        }[issuer]
    name = (ctx.merchant.card_descriptor if ctx.merchant else None) or _name(ctx)
    name = name.rsplit(" ", 2)[0] if name.endswith((" IN", " US", " IE")) else name
    return {
        "HDFC_CARD": f"Spent Rs.{amount} On HDFC Bank Card {mask} At {name} On "
        f"{local.strftime('%Y-%m-%d:%H:%M:%S')} Not You? To Block+Reissue Call 18002586161/SMS "
        f"BLOCK CC {mask} to 7308080808",
        "ICICI_CARD": f"INR {amount} spent using ICICI Bank Card XX{mask} on "
        f"{local.strftime('%d-%b-%y')} on {name}. If not you, call 1800 2662/SMS BLOCK {mask} to "
        "9215676766",
        "SBI_CARD": f"Rs.{amount} spent on your SBI Credit Card ending {mask} at {name} on "
        f"{local.strftime('%d/%m/%y')}. Trxn. not done by you? Report at "
        "https://sbicard.com/Dispute",
        "AMEX": f"Alert: You've spent INR {amount} on your AMEX card ** {mask} at {name} on "
        f"{local.strftime('%d %B, %Y')} at {local.strftime('%I:%M %p')} IST. Call 18004190691 if "
        "this was not made by you.",
    }[issuer]


# ---------------------------------------------------------------- UPI app notifications


def _upi_notification(ctx: TxContext) -> str:
    amount = f"₹{_rupees(ctx.amount_paise).removesuffix('.00')}"
    merchant = ctx.merchant
    person = merchant is not None and merchant.category in {
        "friend_transfer",
        "family_support",
        "rent",
        "freelance_income",
    }
    shown = (
        (merchant.upi_name or merchant.merchant).title() if person and merchant else _merchant(ctx)
    )
    bank = BANK_NAMES[ctx.institution]
    if ctx.is_credit:
        return {
            "Google Pay": f"{shown} paid you {amount}\nReceived in {bank} ••{ctx.account_mask}",
            "PhonePe": f"Received {amount} from {shown}\nCredited to {bank} - {ctx.account_mask}",
            "Paytm": f"Received {amount} from {shown}\nIn {bank} a/c ••{ctx.account_mask}",
        }[ctx.upi_app]
    return {
        "Google Pay": f"You paid {amount} to {shown}\nPaid from {bank} ••{ctx.account_mask}",
        "PhonePe": f"{amount} paid to {shown} successfully\nDebited from {bank} - "
        f"{ctx.account_mask}",
        "Paytm": f"Paid {amount} to {shown}\nFrom {bank} a/c ••{ctx.account_mask}",
    }[ctx.upi_app]


def _merchant(ctx: TxContext) -> str:
    return ctx.merchant.merchant if ctx.merchant else "Merchant"


# ---------------------------------------------------------------- per transaction


def sources_for(ctx: TxContext, *, on_statement: bool, is_card: bool) -> list[Rendered]:
    """Every source this transaction would have shown up in, most immediate first.

    `on_statement` is False for card purchases in the current, not yet billed cycle: they've
    only been seen by SMS so far.
    """
    sources: list[Rendered] = []
    if ctx.channel == TransactionChannel.UPI and not is_card:
        sources.append(Rendered(SourceKind.UPI_NOTIFICATION, ctx.upi_app, _upi_notification(ctx)))
    sms = _card_sms(ctx) if is_card else _bank_sms(ctx)
    if sms is not None:
        is_upi = ctx.channel == TransactionChannel.UPI
        sender = UPI_SMS_SENDERS.get(ctx.institution) if is_upi else None
        sources.append(Rendered(SourceKind.SMS, sender or SMS_SENDERS[ctx.institution], sms))
    if on_statement:
        if is_card:
            line = card_statement_line(ctx)
            sources.append(Rendered(SourceKind.CARD_STATEMENT, ctx.institution, line))
        else:
            line = bank_statement_line(ctx)
            sources.append(Rendered(SourceKind.BANK_STATEMENT, ctx.institution, line))
    return sources
