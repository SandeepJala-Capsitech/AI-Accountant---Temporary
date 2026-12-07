"""A client's coding memory: the rules a person makes by correcting a line's account and saying "Always". What a rule
matches, which rule wins when several do, and what can't be remembered. Pure functions: storing memories is the
client's job and applying them is matching's."""
from __future__ import annotations

import re
from typing import Optional, Sequence

from . import accounts, payees
from .errors import InvalidInput
from .models import BusinessSettings, Memory, MemoryDraft, Transaction


def payee_key(text: Optional[str]) -> str:
    """A payee's name as a memory keeps it: lower case, without punctuation or the words a company's name carries
    that don't tell one company from another ("TROOLI LTD" and "Trooli Limited" are both "trooli")."""
    return " ".join(payees._words(text))


def line_tokens(text: Optional[str]) -> tuple[str, ...]:
    """The lowercase runs of letters and digits in a line's text, in order."""
    return tuple(re.findall(r"[a-z0-9]+", (text or "").lower()))


def choice_words(text: Optional[str]) -> frozenset[str]:
    """The words of a line a person can pick to narrow a rule: those of three letters or more with no digit, which
    leaves out references, dates and amounts."""
    return frozenset(t for t in line_tokens(text) if len(t) > 2 and not any(c.isdigit() for c in t))


def matches(m: Memory, tx: Transaction) -> bool:
    """Whether the memory codes the line: its direction fits; its payee, if it has one, is the line's whole payee
    (after payee_key: "TROOLI LTD" and "Trooli Limited" are both "trooli") or, for a line with no payee, a run of
    whole words of its description; and each of its words starts a word of the description ("longcroft" fits
    "Longcroft1301", "pay" fits "PAYJUNE"). The whole name, not a word inside it: the learning test on the
    workbooks showed "tide" catching every "... Tide Card" line, "angel" catching "DEBORAH ANGEL" and initials
    matching inside other names."""
    if m.direction is not None and m.direction != tx.direction:
        return False
    tokens = line_tokens(tx.description)
    if m.payee:
        named = payee_key(tx.counterparty)
        if named:
            if named != m.payee:
                return False
        else:
            wanted = m.payee.split()
            n = len(wanted)
            if not any(list(tokens[i:i + n]) == wanted for i in range(len(tokens) - n + 1)):
                return False
    return all(any(t.startswith(w) for t in tokens) for w in m.words)


def specificity(m: Memory) -> int:
    """How narrow a memory is: 3 for a payee and words, 2 for words only, 1 for a payee only."""
    return (1 if m.payee else 0) + (2 if m.words else 0)


def pick(memories: Sequence[Memory], tx: Transaction) -> Optional[Memory]:
    """The memory that codes the line: of those that match, the most specific, and of those the newest."""
    found = [m for m in memories if matches(m, tx)]
    return max(found, key=lambda m: (specificity(m), m.made_at), default=None)


def describe(m: MemoryDraft) -> str:
    """What a memory matches, as people read it: "TROOLI", "D SMALLMAN mentioning roof", "lines mentioning
    longcroft". The one place that says it: the line a memory codes, the change log and the memory list."""
    words = " and ".join(m.words)
    if m.payee and words:
        return f"{m.payee.upper()} mentioning {words}"
    return m.payee.upper() if m.payee else f"lines mentioning {words}"


def check(draft: MemoryDraft, settings: BusinessSettings) -> None:
    """Refuse what can't be remembered, with a plain sentence: a rule with neither payee nor words (it would code
    every line); an account that isn't in the chart; Suspense; one of the client's own banks or cards, or any bank
    or card account; an owner's account the business type can't use; and a payee that sells everything, unless the
    rule has words to narrow it."""
    for word in draft.words:
        if not re.fullmatch(r"[a-z0-9]+", word):
            raise InvalidInput(f"'{word}' can't be a word to match: each is one run of lowercase letters or digits.")
    if not payee_key(draft.payee) and not draft.words:
        raise InvalidInput("A memory needs a payee or some words to match, or it would code every line.")
    check_account(draft.account_code, settings)
    shop = payees.sells_everything(draft.payee)
    if shop and not draft.words:
        raise InvalidInput(f"{shop} sells everything, so a memory for it needs a word to narrow it, like 'kindle'.")


def check_account(code: str, settings: BusinessSettings) -> None:
    """Refuse an account lines can't be remembered as going to, with a plain sentence: one not in the chart,
    Suspense, a bank or card account, or an owner's account the business type can't use."""
    if code not in accounts.BY_CODE:
        raise InvalidInput(f"Account {code} is not in the chart of accounts, so it can't be remembered.")
    if code == accounts.SUSPENSE:
        raise InvalidInput("Suspense can't be remembered: it is where lines wait for an account.")
    if code in settings.bank_accounts or code in accounts.ALL_BANK_CODES:
        raise InvalidInput(f"Account {code} is a bank or card account, so lines can't be remembered as going to it.")
    if code in accounts.OWNER_CODES and code not in accounts.owner_codes(settings.business_type, settings.owners):
        raise InvalidInput(f"Account {code} is not one this kind of business can use, so it can't be remembered.")
