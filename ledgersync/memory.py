"""A client's coding memory: the rules a person makes by correcting a line's account and saying "Always". What a rule
matches, which rule wins when several do, which rules code a line of each year, and what can't be remembered. Pure
functions: storing memories is the client's job and applying them is matching's."""
from __future__ import annotations

import datetime as dt
import re
from typing import Iterable, Mapping, Optional, Sequence

from . import accounts, payees
from .errors import InvalidInput
from .models import BusinessSettings, Memory, MemoryDraft, Transaction

# The shortest word a memory matches on: a word of one letter starts a word of nearly every line.
SHORTEST_WORD = 2
# The shortest word a rule on words alone can rest on: shorter ones ("dd", "fp", "ref") start words of lines of every
# kind, from every payee.
KEYWORD_LENGTH = 4


def payee_key(text: Optional[str]) -> str:
    """A payee's name as a memory keeps it: lower case, without punctuation or the words a company's name carries
    that don't tell one company from another ("TROOLI LTD" and "Trooli Limited" are both "trooli")."""
    return " ".join(payees._words(text))


def line_tokens(text: Optional[str]) -> tuple[str, ...]:
    """The lowercase runs of letters and digits in a line's text, in order."""
    return tuple(re.findall(r"[a-z0-9]+", (text or "").lower()))


# A short form written with a dot after each letter ("V.A.T.", "P.A.Y.E"): one word, not its letters.
_DOTTED = re.compile(r"\b[a-z](?:\.[a-z])+\b")


def line_words(text: Optional[str]) -> tuple[str, ...]:
    """The words a memory's words are looked for in: the line's tokens (line_tokens) and each short form written with
    dots as one word ("V.A.T. Charge" holds "vat"). Whole names are still matched on the tokens alone."""
    low = (text or "").lower()
    return line_tokens(low) + tuple(found.replace(".", "") for found in _DOTTED.findall(low))


def choice_words(text: Optional[str]) -> frozenset[str]:
    """The words of a line a person can pick to narrow a rule: those of three letters or more with no digit, which
    leaves out references, dates and amounts; a short form written with dots counts as one ("vat" of "V.A.T.")."""
    return frozenset(t for t in line_words(text) if len(t) > 2 and not any(c.isdigit() for c in t))


def _on(m: Memory, tx: Transaction, default_bank: Optional[str]) -> bool:
    """Whether the line is on the memory's bank or card, if it keeps one: the line's own, or, for a line that names
    none, the client's default bank (default_bank). A line whose bank can't be told is on no memory's."""
    return m.bank_account is None or m.bank_account == (tx.bank_account or default_bank)


def matches(m: Memory, tx: Transaction, default_bank: Optional[str] = None) -> bool:
    """Whether the memory codes the line: its direction fits; the line is on the memory's bank or card, if it keeps
    one (default_bank: the client's default bank, the bank of a line that names none); its payee, if it has one, is
    the line's whole payee (after payee_key: "TROOLI LTD" and "Trooli Limited" are both "trooli"; spacing doesn't
    matter: "mcdonald s" is "MCDONALDS") or, for a line with no payee, a run of whole words of its description; and
    each of its words starts a word of the description ("longcroft" fits "Longcroft1301", "pay" fits "PAYJUNE", "vat"
    fits "V.A.T.": line_words). The whole name, not a word inside it: the learning test on the workbooks showed "tide"
    catching every "... Tide Card" line, "angel" catching "DEBORAH ANGEL" and initials matching inside other names."""
    if m.direction is not None and m.direction != tx.direction:
        return False
    if not _on(m, tx, default_bank):
        return False
    tokens = line_tokens(tx.description)
    if m.payee:
        named = payee_key(tx.counterparty)
        if named:
            if named.replace(" ", "") != m.payee.replace(" ", ""):
                return False
        elif not _in_words(m.payee, tokens):
            return False
    if not m.words:
        return True
    words = line_words(tx.description)
    return all(any(t.startswith(w) for t in words) for w in m.words)


def _starts(tokens: Sequence[str]) -> frozenset[str]:
    """Every start of every word of a line ("p", "pa", "pay", ... of "payjune"): a memory's word fits the line when it
    is one of them, as matches has it."""
    return frozenset(t[:k] for t in tokens for k in range(1, len(t) + 1))


def _fits(m: Memory, tx: Transaction, default_bank: Optional[str], starts: frozenset[str]) -> bool:
    """Whether the line, with those starts of words (_starts), fits the memory's direction, bank and words."""
    return ((m.direction is None or m.direction == tx.direction) and _on(m, tx, default_bank)
            and all(w in starts for w in m.words))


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


def _rank(m: Memory) -> tuple[int, str, int]:
    """How a memory ranks among those that match a line: the most specific first, then the newest, then, of two made
    in the same second, the one made last (memory numbers rise)."""
    return specificity(m), m.made_at, m.id


def pick(memories: Iterable[Memory], tx: Transaction, default_bank: Optional[str] = None) -> Optional[Memory]:
    """The memory that codes the line: of those that match, the most specific, of those the newest, and of two made in
    the same second the one made last. Tries each memory; Index finds the same one with a lookup. default_bank: the
    client's default bank, the bank of a line that names none."""
    return max((m for m in memories if matches(m, tx, default_bank)), key=_rank, default=None)


class Index:
    """Memories laid out so the one that codes a line is found by looking the line up, not by trying every memory on it
    (spec section 7: a lookup per line; trying 330 memories on each of 7,800 lines took 8.6 seconds a
    recalculation): payee memories by their payee with the spaces taken out (spacing doesn't matter, as matches has
    it), rules on words alone by their longest word, and the line's words split into tokens once. pick gives what the
    module's pick gives for the same memories and default bank (the client's: a line's that names none)."""

    def __init__(self, memories: Iterable[Memory], default_bank: Optional[str] = None):
        self._default_bank = default_bank
        self._by_payee: dict[str, list[Memory]] = {}
        self._by_word: dict[str, list[Memory]] = {}
        self._everywhere: list[Memory] = []   # neither payee nor words: check refuses one, but one would match all
        for m in memories:
            if m.payee:
                self._by_payee.setdefault(m.payee.replace(" ", ""), []).append(m)
            elif m.words:
                self._by_word.setdefault(max(m.words, key=len), []).append(m)
            else:
                self._everywhere.append(m)
        self._longest = max(map(len, self._by_payee), default=0)

    def pick(self, tx: Transaction) -> Optional[Memory]:
        """The memory that codes the line: as the module's pick would choose it from these memories."""
        if not (self._by_payee or self._by_word or self._everywhere):
            return None
        tokens = line_tokens(tx.description)
        named = payee_key(tx.counterparty)
        if named:   # the line's whole payee, spaces ignored
            found = list(self._by_payee.get(named.replace(" ", ""), ()))
        else:       # a run of whole words of the description (_in_words says which)
            found = [m for run in self._runs(tokens) for m in self._by_payee.get(run, ()) if _in_words(m.payee, tokens)]
        starts: frozenset[str] = frozenset()
        if self._by_word or any(m.words for m in found):
            starts = _starts(line_words(tx.description))
            # A rule on words alone can fit only a line one of whose words starts with its longest word.
            keys = (w for w in self._by_word if w in starts) if len(self._by_word) < len(starts) else (
                w for w in starts if w in self._by_word)
            found += [m for w in keys for m in self._by_word[w]]
        found += self._everywhere
        return max((m for m in found if _fits(m, tx, self._default_bank, starts)), key=_rank, default=None)

    def _runs(self, tokens: Sequence[str]) -> set[str]:
        """The line's runs of whole words, each joined without spaces, no longer than the longest payee kept: a payee a
        line with no payee names is one of them."""
        runs = set()
        for i in range(len(tokens)):
            joined = ""
            for token in tokens[i:]:
                joined += token
                if len(joined) > self._longest:
                    break
                runs.add(joined)
        return runs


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
    worked out once, with its Index."""

    def __init__(self, settings: BusinessSettings):
        self._settings = settings
        self._sets: dict[Optional[str], tuple[Memory, ...]] = {}
        self._indexes: dict[Optional[str], Index] = {}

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
        """The memory that codes the line, of those that code a line of its day (pick), looked up in their Index."""
        at = self.closed_at(tx.date)
        if at not in self._indexes:
            self._indexes[at] = Index(self.on(tx.date), self._settings.bank_account)
        return self._indexes[at].pick(tx)


def describe(m: MemoryDraft, banks: Optional[Mapping[str, str]] = None) -> str:
    """What a memory matches, as people read it: "TROOLI", "D SMALLMAN mentioning roof", "lines mentioning
    longcroft", and, for one kept for one bank or card, which ("lines mentioning received on Company Credit Card",
    named from banks, the client's bank and card names by code). The one place that says it: the line a memory codes,
    the change log and the memory list."""
    words = " and ".join(m.words)
    if m.payee and words:
        said = f"{m.payee.upper()} mentioning {words}"
    else:
        said = m.payee.upper() if m.payee else f"lines mentioning {words}"
    if m.bank_account:
        said += f" on {(banks or {}).get(m.bank_account) or f'account {m.bank_account}'}"
    return said


# Names the reader gives lines of many different kinds: a bank's charges and interest, transfers, card payments. A
# payee whose whole name is one of these says nothing of what the line is for: Green Courier's reader named 391 lines
# "Bank" (discounting charges, service charges, VAT on the bank's fees, transfers), and one Always on a VAT charge
# moved 348 of them off Bank Charges (in-app test, 8 Dec 2026).
GENERIC_NAMES = frozenset({"bank", "transfer", "card", "payment", "payments", "direct debit", "standing order",
                           "faster payment", "bill payment", "online banking", "cash", "cheque", "deposit",
                           "withdrawal", "interest", "charge", "charges", "fee", "fees", "refund", "sundry", "unknown",
                           "other"})
_GENERIC_WORDS = frozenset(word for name in GENERIC_NAMES for word in name.split())


def _own_banks(settings: Optional[BusinessSettings]) -> frozenset[str]:
    """The client's own banks and card providers as payee keys, spaces taken out (as matches compares payees): each
    word of its bank and card accounts' names but the generic ones and those with a digit ("revolut" and "business"
    of "Revolut Business 1234"), and those words together ("revolutbusiness"). A payee with one of these names is the
    bank itself: its fees, its interest, its loans and the money moved through it."""
    keys: set[str] = set()
    for name in (settings.bank_names.values() if settings else ()):
        words = [w for w in payee_key(name).split() if w not in _GENERIC_WORDS and not any(c.isdigit() for c in w)]
        keys.update(words)
        if words:
            keys.add("".join(words))
    return frozenset(keys)


def many_kinds(payee: Optional[str], settings: Optional[BusinessSettings] = None) -> bool:
    """Whether the payee's name is one the lines of many different kinds carry: once its generic banking words are
    taken out ("bank", "transfer", "card", "fee": GENERIC_NAMES' words), nothing is left ("Bank", "Bank Transfer",
    "Card Fee") or only one of the client's own banks or card providers ("REVOLUT" for a client banking with Revolut
    Business, "Revolut Ltd" too, "Tide Bank" for one banking with Tide). A word of its own makes it a payee: "Card
    Factory", "Bank of Scotland Mortgage", "Lloyds Pharmacy"."""
    words = payee_key(payee).split()
    if not words:
        return False
    left = "".join(w for w in words if w not in _GENERIC_WORDS)
    return not left or left in _own_banks(settings)


def too_wide(payee: str, settings: Optional[BusinessSettings] = None) -> Optional[str]:
    """Why a payee's memory needs words, in a sentence: it sells everything (Amazon, PayPal), is paid for many
    different things (HMRC), or is a name on many different kinds of line (many_kinds: "Bank", the client's own bank),
    so one account for all its lines would be wrong for most; None for anyone else. settings: the client's, whose
    bank and card names many_kinds reads."""
    shop = payees.sells_everything(payee)
    if shop:
        return f"{shop} sells everything, so a memory for it needs a word to narrow it, like 'kindle'."
    many = payees.paid_for_many_things(payee)
    if many:
        return f"{many} is paid for many different things, so a memory for it needs words that tell this kind apart."
    if many_kinds(payee, settings):
        return (f"{payee.strip()} is a name on many different kinds of line, so a memory for it needs words that tell "
                "this kind apart.")
    return None


def check(draft: MemoryDraft, settings: BusinessSettings) -> None:
    """Refuse what can't be remembered, with a plain sentence: a rule with neither payee nor words (it would code
    every line); a word of one letter (it starts a word of nearly every line); a rule on words alone with no word of
    KEYWORD_LENGTH or more ("dd", "fp", "ref" start words of lines of every kind, so it would recode nearly every line
    in both directions; with a payee, "pay" is fine); an account lines can't be remembered as going to
    (check_account); a bank or card to keep it for that isn't one of the client's; and a payee that sells everything,
    is paid for many different things (HMRC) or is a name on many different kinds of line ("Bank", the client's own
    bank: too_wide), unless the rule has words to narrow it."""
    for word in draft.words:
        if not re.fullmatch(r"[a-z0-9]+", word):
            raise InvalidInput(f"'{word}' can't be a word to match: each is one run of lowercase letters or digits.")
        if len(word) < SHORTEST_WORD:
            raise InvalidInput(f"'{word}' is too short to match on: one letter starts a word of nearly every line.")
    if not payee_key(draft.payee) and not draft.words:
        raise InvalidInput("A memory needs a payee or some words to match, or it would code every line.")
    if not payee_key(draft.payee) and max(map(len, draft.words)) < KEYWORD_LENGTH:
        raise InvalidInput(f"A memory with no payee needs a word of {KEYWORD_LENGTH} or more letters or digits: "
                           f"shorter ones, like '{draft.words[0]}', start words in lines of every kind.")
    check_account(draft.account_code, settings)
    if draft.bank_account is not None and draft.bank_account not in settings.bank_accounts:
        raise InvalidInput(f"Account {draft.bank_account} isn't one of this client's banks or cards, so a memory "
                           "can't be kept for its lines.")
    wide = too_wide(draft.payee, settings)
    if wide and not draft.words:
        raise InvalidInput(wide)


def choosable_codes(settings: BusinessSettings) -> frozenset[str]:
    """The accounts a row of the client can be coded to, from its settings (ledger.settings_for): its kind of
    business, its banks and cards as ledger.bank_choices offers them (none for a client with one account, which keeps
    the chart's usual offer) and its owners. The row's Edit refuses any other (ledger._choosable_codes calls this), and
    so does a memory (check_account)."""
    banks = settings.bank_accounts if len(settings.bank_accounts) > 1 else ()
    return frozenset(a.code for a in accounts.choosable(settings.business_type, banks,
                                                        tuple((slot, "") for slot in settings.owners)))


def check_account(code: str, settings: BusinessSettings) -> None:
    """Refuse an account lines can't be remembered as going to, with a plain sentence: one not in the chart,
    Suspense, a bank or card account, an owner's account the business type can't use, or any other account the row's
    Edit refuses for the client (choosable_codes: one kept for the ledger's own entries, like 2301, the part of a loan
    due after a year, which the year end splits off 2300). A memory codes what a person could have coded."""
    if code not in accounts.BY_CODE:
        raise InvalidInput(f"Account {code} is not in the chart of accounts, so it can't be remembered.")
    if code == accounts.SUSPENSE:
        raise InvalidInput("Suspense can't be remembered: it is where lines wait for an account.")
    if code in settings.bank_accounts or code in accounts.ALL_BANK_CODES:
        raise InvalidInput(f"Account {code} is a bank or card account, so lines can't be remembered as going to it.")
    if code in accounts.OWNER_CODES and code not in accounts.owner_codes(settings.business_type, settings.owners):
        raise InvalidInput(f"Account {code} is not one this kind of business can use, so it can't be remembered.")
    if code not in choosable_codes(settings):
        raise InvalidInput(f"{accounts.BY_CODE[code].name} can't be chosen on a bank line, so a memory can't code "
                           "lines to it.")
