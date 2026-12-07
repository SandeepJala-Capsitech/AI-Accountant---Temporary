"""A client's coding memory: the rules a person makes by correcting a line's account and saying "Always". What a rule
matches, which rule wins when several do, which rules code a line of each year, and what can't be remembered. Pure
functions: storing memories is the client's job and applying them is matching's."""
from __future__ import annotations

import datetime as dt
import re
from typing import Iterable, Optional, Sequence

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
    (after payee_key: "TROOLI LTD" and "Trooli Limited" are both "trooli"; spacing doesn't matter: "mcdonald s" is
    "MCDONALDS") or, for a line with no payee, a run of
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
            if named.replace(" ", "") != m.payee.replace(" ", ""):
                return False
        elif not _in_words(m.payee, tokens):
            return False
    return all(any(t.startswith(w) for t in tokens) for w in m.words)


def _in_words(payee: str, tokens: Sequence[str]) -> bool:
    """Whether the payee is a run of whole words of the description: its words in order, or a name spaced the other
    way when one side is a single word ("mcdonald s" is "MCDONALDS"; "buyaplan" is "BUY A PLAN")."""
    wanted = payee.split()
    n = len(wanted)
    if any(list(tokens[i:i + n]) == wanted for i in range(len(tokens) - n + 1)):
        return True
    joined = "".join(wanted)
    if n > 1:
        return joined in tokens
    return any("".join(tokens[i:j]) == joined for i in range(len(tokens)) for j in range(i + 2, len(tokens) + 1)
               if len("".join(tokens[i:j])) <= len(joined))


def specificity(m: Memory) -> int:
    """How narrow a memory is: 3 for a payee and words, 2 for words only, 1 for a payee only."""
    return (1 if m.payee else 0) + (2 if m.words else 0)


def pick(memories: Iterable[Memory], tx: Transaction) -> Optional[Memory]:
    """The memory that codes the line: of those that match, the most specific, and of those the newest."""
    found = [m for m in memories if matches(m, tx)]
    return max(found, key=lambda m: (specificity(m), m.made_at), default=None)


def in_force(memories: Iterable[Memory], at: Optional[str] = None) -> tuple[Memory, ...]:
    """The memories in force at the time at (ISO): made by then and not forgotten by then; with no time, those in
    force now (not forgotten). A year closed at that time keeps them, so its figures don't move when a memory is made
    or forgotten later (final review C1)."""
    if at is None:
        return tuple(m for m in memories if m.forgotten_at is None)
    then = _moment(at)
    return tuple(m for m in memories if _moment(m.made_at) <= then
                 and (m.forgotten_at is None or _moment(m.forgotten_at) > then))


def _moment(iso: str) -> dt.datetime:
    """A time as kept (ISO), to compare: one written without its zone is taken as UTC, as the store writes times."""
    moment = dt.datetime.fromisoformat(iso)
    return moment if moment.tzinfo else moment.replace(tzinfo=dt.timezone.utc)


class Memories:
    """The client's memories as they code its lines (the settings' memories and closed years): a closed year's lines
    by those in force when it closed, so it keeps its figures whatever is made or forgotten since; any other line's,
    an undated one's too, by those in force now. Reopened, a year's lines are coded by those in force now. Each set is
    worked out once."""

    def __init__(self, settings: BusinessSettings):
        self._settings = settings
        self._sets: dict[Optional[str], tuple[Memory, ...]] = {}

    def closed_at(self, day: Optional[dt.date]) -> Optional[str]:
        """When the closed year holding the day was closed; None for a day of an open year, or no day."""
        if day is None:
            return None
        return next((c.closed_at for c in self._settings.closed_years if c.start <= day <= c.end), None)

    def on(self, day: Optional[dt.date]) -> tuple[Memory, ...]:
        """The memories that code a line of that day."""
        at = self.closed_at(day)
        if at not in self._sets:
            self._sets[at] = in_force(self._settings.memories, at)
        return self._sets[at]

    def pick(self, tx: Transaction) -> Optional[Memory]:
        """The memory that codes the line, of those that code a line of its day (pick)."""
        return pick(self.on(tx.date), tx)


def describe(m: MemoryDraft) -> str:
    """What a memory matches, as people read it: "TROOLI", "D SMALLMAN mentioning roof", "lines mentioning
    longcroft". The one place that says it: the line a memory codes, the change log and the memory list."""
    words = " and ".join(m.words)
    if m.payee and words:
        return f"{m.payee.upper()} mentioning {words}"
    return m.payee.upper() if m.payee else f"lines mentioning {words}"


def too_wide(payee: str) -> Optional[str]:
    """Why a payee's memory needs words, in a sentence: it sells everything (Amazon, PayPal) or is paid for many
    different things (HMRC), so one account for all its lines would be wrong for most; None for anyone else."""
    shop = payees.sells_everything(payee)
    if shop:
        return f"{shop} sells everything, so a memory for it needs a word to narrow it, like 'kindle'."
    many = payees.paid_for_many_things(payee)
    if many:
        return f"{many} is paid for many different things, so a memory for it needs words that tell this kind apart."
    return None


def check(draft: MemoryDraft, settings: BusinessSettings) -> None:
    """Refuse what can't be remembered, with a plain sentence: a rule with neither payee nor words (it would code
    every line); an account that isn't in the chart; Suspense; one of the client's own banks or cards, or any bank
    or card account; an owner's account the business type can't use; and a payee that sells everything or is paid for many different things (HMRC), unless the
    rule has words to narrow it."""
    for word in draft.words:
        if not re.fullmatch(r"[a-z0-9]+", word):
            raise InvalidInput(f"'{word}' can't be a word to match: each is one run of lowercase letters or digits.")
    if not payee_key(draft.payee) and not draft.words:
        raise InvalidInput("A memory needs a payee or some words to match, or it would code every line.")
    check_account(draft.account_code, settings)
    wide = too_wide(draft.payee)
    if wide and not draft.words:
        raise InvalidInput(wide)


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
