"""Remembering a coding, as the pages and the chat offer it: what "Always" would do after a person codes a bank or card
line (the offer), the client's memory list for a year, and making and forgetting a memory. Matching applies the
memories (matching._remembered); this works out what they do, and keeps them."""
from __future__ import annotations

import datetime as dt
from collections import Counter
from typing import Iterable, Mapping, Optional, Sequence

from . import books, ledger, matching, memory, payees
from .accounts import BY_CODE
from .errors import InvalidInput, NotFound
from .models import (AccountLines, BusinessSettings, ChangeDraft, Memory, MemoryDraft, MemoryPreview, MemoryView,
                     RememberOffer, Transaction)
from .store_mongo import MongoStore

NO_PAYEE = "This line names no payee, so only words can be remembered."
MAX_CHOICES = 3   # the narrower rules an offer suggests
# The memory an offer tries before it is made: an id no memory has, and newer than every memory kept, as the one
# being made is, so it wins over another memory as narrow as it (memory.pick).
_TRIED, _NEWEST = -1, "9999-12-31T23:59:59+00:00"


def words_of(words: Iterable[str]) -> tuple[str, ...]:
    """Words as a memory keeps them and memory.check takes them: lower case, without the spaces around them; those
    left empty are dropped."""
    return tuple(w for w in (w.strip().lower() for w in words) if w)


def _account_name(code: str) -> str:
    found = BY_CODE.get(code)
    return found.name if found else code


def summary(verb: str, m: Memory, banks: Optional[Mapping[str, str]] = None) -> str:
    """The change log's line for a memory made or forgotten: "Remembered: TROOLI → Telephone and Internet" (banks: the
    client's bank and card names by code, naming the one a memory is kept for)."""
    return f"{verb}: {memory.describe(m, banks)} → {_account_name(m.account_code)}"


def bank_names(store: MongoStore, client_id: int) -> dict[str, str]:
    """The client's bank and card accounts' names by code, as a memory kept for one of them is described."""
    return {a.code: a.name for a in store.get_client(client_id).bank_accounts}


def _bank_of(tx: Transaction, settings: BusinessSettings) -> str:
    """The line's bank or card: its own, or the client's default bank for a line that names none."""
    return tx.bank_account or settings.bank_account


def _open(tx: Transaction, kept: memory.Memories) -> bool:
    """Whether the line is in an open year (or not dated): the one a memory made now codes."""
    return kept.closed_at(tx.date) is None


def _codable(tx: Transaction) -> bool:
    """Whether a memory could code the line, but for a person's choice: a booked bank or card line, and not the cash
    a till client's summaries move to the bank (as matching._remembered)."""
    return (tx.document_type == "statement" and matching.booked_line(tx)
            and not any(i.code == "till_takings" for i in tx.issues))


def _persons(tx: Transaction) -> bool:
    """Whether a person coded the line: chosen, and not by a memory."""
    return tx.account_chosen and tx.remembered_by is None


def view(m: Memory, rows: Sequence[Transaction], settings: BusinessSettings,
         kept: Optional[memory.Memories] = None) -> MemoryView:
    """The memory as the list shows it, worked out over the rows (matched, with the client's memories): the lines it
    codes, the client's other memories that match one of them and code a line of its year (a closed year's: those in
    force when it closed, as matching has them), and, while it is in use, the lines it would code that a person coded
    to another account. kept: the client's memories by year (memory.Memories), when the caller has them already."""
    kept = kept or memory.Memories(settings)
    coded = [tx for tx in rows if tx.remembered_by == m.id]
    default = settings.bank_account
    overlaps = sorted({o.id for tx in coded for o in kept.on(tx.date)
                       if o.id != m.id and memory.matches(o, tx, default)})
    overridden = 0 if m.forgotten_at else sum(
        1 for tx in rows if _persons(tx) and _codable(tx) and tx.account_code != m.account_code
        and any(o.id == m.id for o in kept.on(tx.date)) and memory.matches(m, tx, default))
    return MemoryView(**m.model_dump(), description=memory.describe(m, settings.bank_names),
                      account_name=_account_name(m.account_code),
                      lines=len(coded), overlaps=overlaps, overridden=overridden)


def views(store: MongoStore, client_id: int, year_start: dt.date) -> list[MemoryView]:
    """The client's memories as its memory list shows them for the year, counted over the year's rows: those that
    apply first, then those forgotten, the newest first in each. NotFound for a client or a year that isn't there."""
    built = books.ledger(store, client_id, year_start)
    settings = ledger.settings_for(built.client)
    kept = memory.Memories(settings)
    listed = sorted(built.client.memories, key=lambda m: (m.forgotten_at is not None, -m.id))
    return [view(m, built.transactions, settings, kept) for m in listed]


def _choices(row: Transaction, rows: Sequence[Transaction], payee: str, account_code: str,
             settings: BusinessSettings, was: Optional[str] = None) -> list[list[str]]:
    """The words of the row that tell its payee's open-year lines of its own direction apart (the memory made takes
    it; for a row with no payee, all the open-year lines of that direction on the row's bank or card, which the rule
    on words alone made from it is kept for): held by some of them but not all, and not
    the payee's own words, a statement's usual noise ("faster", "payment") or words that say nothing of what was
    bought (matching.CHOICE_NOISE: "www", "gbr", "received"); for a row with no payee, only words a rule on words
    alone can rest on (memory.KEYWORD_LENGTH or more); for a shop that sells everything, only words at most half its
    lines hold, since one most of them hold ("digital" of Amazon's) makes what is in effect a memory for the whole
    shop. Not for HMRC or a name on many kinds of line ("Bank"): there the word that tells a kind apart is often one
    most of its lines hold ("paye"; "discounting", on 301 of Green Courier's 391 "Bank" lines), and the ranking below
    puts the words that split its lines first. At most MAX_CHOICES, each a narrower rule that still codes the row,
    those that split the lines by their account first: the fewest held by the payee's other lines on an account
    other than was (the row's account as the app had it, before the person changed it) or account_code (where the
    memory codes them anyway), so a word the lines like this one hold and the lines the app coded elsewhere lack
    ("rate" of Revolut's conversions, not its fees) comes before one both hold ("gbp"); then those other lines hold
    too, fewest first, so the narrower memory errs to asking ("vat" of Green Courier's "V.A.T. Charge" before
    "charge", which its Bank Charges lines hold); last those only the row holds."""
    kept = memory.Memories(settings)
    lines = [tx for tx in rows if tx.document_type == "statement" and matching.booked_line(tx) and _open(tx, kept)
             and tx.direction == row.direction]
    if payee:
        plain = Memory(payee=payee, direction=row.direction, account_code=account_code, how="correction", id=_TRIED,
                       made_at=_NEWEST)
        lines = [tx for tx in lines if memory.matches(plain, tx)]
    else:   # the rule on words alone is kept for the row's bank or card: only its lines count
        lines = [tx for tx in lines if _bank_of(tx, settings) == _bank_of(row, settings)]
    told = memory.choice_words(row.description) - set(payee.split()) - matching._IGNORED - matching.CHOICE_NOISE
    own = {w for w in told if payee or len(w) >= memory.KEYWORD_LENGTH}
    held: Counter = Counter()
    elsewhere: Counter = Counter()   # held by another of the payee's lines on another account
    settled = {was or row.account_code, account_code}
    for tx in lines:
        found = memory.choice_words(tx.description) & own
        held.update(found)
        if tx is not row and tx.account_code not in settled:
            elsewhere.update(found)
    most = len(lines) / 2 if payee and payees.sells_everything(payee) else len(lines) - 1
    ranked = sorted((w for w, n in held.items() if n <= most), key=lambda w: (elsewhere[w], held[w] < 2, held[w], w))
    return [[w] for w in ranked[:MAX_CHOICES]]


def _as_the_app_had_it(b: books._Books, k: int, row: Transaction) -> str:
    """The row's account before a person changed it: as read, kept as the row's original at its first edit; never
    edited, as it is."""
    original = b.stored[k].original
    return (original or {}).get("account_code") or row.account_code


def _place(b: books._Books, row_id: int) -> int:
    """The row's place among the client's rows. NotFound for a row the client hasn't."""
    k = next((n for n, row in enumerate(b.stored) if row.id == row_id), None)
    if k is None:
        raise NotFound("That row was not found.")
    return k


def _trial(b: books._Books, settings: BusinessSettings, rows: Sequence[Transaction], draft: MemoryDraft,
           keep: Optional[int] = None) -> tuple[list[int], list[MemoryView]]:
    """What the memory drafted would do once kept, tried on all the client's rows (rows: as they are matched now): the
    places of the open-year lines it would recode, those it would code (not a person's, a transfer both statements
    show, or a till's cash) that aren't on its account already, but for keep (the row it is made from); and the
    memories in use whose lines those are now. The memory it replaces, if any, is tried as forgotten. A closed year's
    lines keep the memories they closed with, so it recodes none of them."""
    tried = Memory(**{**draft.model_dump(), "payee": memory.payee_key(draft.payee), "id": _TRIED, "made_at": _NEWEST})
    others = tuple(m.model_copy(update={"forgotten_at": _NEWEST}) if m.id == draft.replaces and m.forgotten_at is None
                   else m for m in settings.memories)
    after, _ = books._matched(b, settings.model_copy(update={"memories": (*others, tried)}))
    recoded = [n for n, tx in enumerate(after)
               if n != keep and tx.remembered_by == _TRIED and rows[n].account_code != draft.account_code]
    taken = {rows[n].remembered_by for n in recoded} - {None, draft.replaces}
    return recoded, [view(m, rows, settings) for m in settings.memories if m.id in taken]


def _from_accounts(recoded: Sequence[int], rows: Sequence[Transaction]) -> list[AccountLines]:
    """The accounts the lines an offer would recode (their places in rows) are on now, with how many on each, most
    first: what the page names, so a person sees lines leave an account the app had right ("now on Bank Charges (7)
    and Suspense (2)")."""
    on = Counter(rows[n].account_code for n in recoded)
    return [AccountLines(code=code, name=_account_name(code), lines=n)
            for code, n in sorted(on.items(), key=lambda item: (-item[1], _account_name(item[0])))]


def offer(store: MongoStore, client_id: int, row_id: int, account_code: str,
          words: tuple[str, ...] = ()) -> RememberOffer:
    """What "Always" would do for the row coded to account_code, with words to narrow the rule: a memory for the
    row's payee (or, for a row that names none, a rule on the words alone), tried on all the client's rows. Its lines
    are the client's other open-year lines it would recode: those it would code (not a person's, a transfer both
    statements show, or a till's cash) that aren't on that account already, with the accounts they are on now
    (from_accounts), and the words offered rank first those that keep the lines the app coded elsewhere out
    (_choices). The memory takes the row's direction: a payee that both pays and charges the client (a bank's
    interest and its fees, Stripe, PayPal, HMRC) would otherwise have one booked as the other with no question; a
    supplier's refund is left to the reader's coding. A rule on words alone is kept for the row's bank or card only
    (bank_account, named as bank_name): made from a card's "PAYMENT RECEIVED - THANK YOU", it would otherwise take a
    customer's payment in on the current account.
    NotFound for an unknown client or row; InvalidInput for a row that isn't a bank or card line, or an account or
    words that can't be remembered."""
    b = books._books(store, client_id)
    k = _place(b, row_id)
    settings = b.settings
    rows, _ = books._matched(b, settings)
    row = rows[k]
    if row.document_type != "statement":
        raise InvalidInput("Only a bank or card line's account can be remembered.")
    words = words_of(words)
    key = memory.payee_key(row.counterparty)
    payee = (row.counterparty or "").strip() if key else ""
    wide = memory.too_wide(payee, settings) if payee else None
    refused = NO_PAYEE if not payee else wide if wide and not words else None
    bank = _bank_of(row, settings)
    draft = MemoryDraft(payee=payee, words=words, direction=row.direction, account_code=account_code,
                        how="correction", from_row=row_id, bank_account=None if payee else bank)
    recoded, overlaps = [], []
    if words or refused is None:   # a rule can be made: a payee rule, or one on the words alone
        memory.check(draft, settings)
        recoded, overlaps = _trial(b, settings, rows, draft, keep=k)
    else:
        memory.check_account(account_code, settings)
    return RememberOffer(payee=payee, account_code=account_code, account_name=_account_name(account_code),
                         direction=row.direction,
                         words_choices=_choices(row, rows, key, account_code, settings,
                                                _as_the_app_had_it(b, k, row)), lines=len(recoded),
                         from_accounts=_from_accounts(recoded, rows), overlaps=overlaps, refused=refused,
                         current=_current(row, rows, settings), bank_account=bank,
                         bank_name=settings.bank_names.get(bank))


def _current(row: Transaction, rows: Sequence[Transaction], settings: BusinessSettings) -> Optional[MemoryView]:
    """The memory in use that codes the row, or, for an open-year line a person has just coded otherwise, would; as
    the list shows it, counted over the open years' lines (those a memory made or changed now codes): the lines it
    codes, and how often people have coded its lines otherwise, this line among them, which the prompt says from
    the second time (a closed year's lines are coded as it closed)."""
    in_use = memory.in_force(settings.memories)
    kept = memory.Memories(settings)
    current: Optional[Memory] = None
    if row.remembered_by is not None:
        current = next((m for m in in_use if m.id == row.remembered_by), None)
    elif row.account_chosen and _codable(row) and _open(row, kept):
        current = memory.pick(in_use, row, settings.bank_account)
    return view(current, [tx for tx in rows if _open(tx, kept)], settings, kept) if current else None


def _checked(draft: MemoryDraft, settings: BusinessSettings) -> MemoryDraft:
    """The draft with its words as words_of has them, once checked: InvalidInput for what can't be remembered
    (memory.check), or when the memory it replaces isn't one in use."""
    draft = draft.model_copy(update={"words": words_of(draft.words)})
    memory.check(draft, settings)
    if draft.replaces is not None and all(m.id != draft.replaces for m in memory.in_force(settings.memories)):
        raise InvalidInput("The memory this one replaces was not found, or it is forgotten already.")
    return draft


def make(store: MongoStore, client_id: int, draft: MemoryDraft) -> Memory:
    """Keeps the memory once it is checked, its words as words_of has them. ClientArchived for an archived client;
    InvalidInput for what can't be remembered (memory.check), or when the memory it replaces isn't one that applies;
    NotFound for an unknown client."""
    client = store.get_client(client_id)
    ledger.require_active(client)
    return store.add_memory(client_id, _checked(draft, ledger.settings_for(client)))


def preview(store: MongoStore, client_id: int, draft: MemoryDraft) -> MemoryPreview:
    """What a memory made by hand would do, before it is kept (spec section 2: a new memory says so when it is made):
    the client's open-year lines it would recode and the memories in use whose lines those are now, tried as the offer
    tries one, with no row; the memory it replaces, if any, as forgotten. Keeps nothing. InvalidInput for what make
    would refuse; NotFound for an unknown client."""
    b = books._books(store, client_id)
    settings = b.settings
    draft = _checked(draft, settings)
    rows, _ = books._matched(b, settings)
    recoded, overlaps = _trial(b, settings, rows, draft)
    shown = draft.model_copy(update={"payee": memory.payee_key(draft.payee)})
    return MemoryPreview(description=memory.describe(shown, settings.bank_names),
                         account_name=_account_name(draft.account_code),
                         lines=len(recoded), overlaps=overlaps)


def forget(store: MongoStore, client_id: int, memory_id: int) -> Memory:
    """Forgets the memory: kept on the client, applied to nothing. ClientArchived for an archived client; NotFound for
    an unknown client or memory, or one forgotten already."""
    ledger.require_active(store.get_client(client_id))
    return store.forget_memory(client_id, memory_id)


def _logged(made: Memory, reason: str, banks: Mapping[str, str]) -> str:
    """The change log's line for a memory made in the chat, with what the person said."""
    line = summary("Remembered in the chat", made, banks)
    return f"{line}. {reason.strip()}" if reason.strip() else line


def _lines(n: int) -> str:
    return f"{n} other line{'' if n == 1 else 's'}"


def _update(store: MongoStore, client_id: int, row_id: int, account_code: str, words: tuple[str, ...],
            replaces: int) -> tuple[MemoryDraft, int]:
    """The memory the chat makes when the person says to update the one that codes the row (replaces) to
    account_code, as the pages' Update the memory makes it: it matches what that one matched, its payee, words and
    direction, with the person's own words in place of its words only when they give some; and how many of the
    client's other open-year lines it would recode. Built from the row instead, a narrow memory ("D SMALLMAN
    mentioning roof") would become a wide one (final review I1). It keeps its bank or card too, or none: one kept for
    every bank's lines stays so, as the pages' Update keeps it. InvalidInput when replaces isn't the memory in use
    that codes the row, or the memory can't be remembered."""
    b = books._books(store, client_id)
    k = _place(b, row_id)
    settings = b.settings
    rows, _ = books._matched(b, settings)
    current = _current(rows[k], rows, settings)
    if current is None or current.id != replaces:
        raise InvalidInput("Only the memory that codes this line can be replaced, and none with that number does.")
    draft = MemoryDraft(payee=current.payee, words=words or current.words, direction=current.direction,
                        account_code=account_code, how="chat", made_by="user", from_row=row_id, replaces=replaces,
                        bank_account=current.bank_account)
    memory.check(draft, settings)
    recoded, _ = _trial(b, settings, rows, draft, keep=k)
    return draft, len(recoded)


def remember_in_chat(store: MongoStore, records, client_id: int, row_id: int, account_code: str,
                     words: Iterable[str] = (), replaces: Optional[int] = None, reason: str = "") -> dict:
    """What the chat does when the person says a coding should always hold: offers the rule, makes it, and records
    the change as the person's, in the chat (the turn settles the books itself afterwards). Gives the result as the
    model is told it: status "remembered" (with a note saying what it will recode), "ask" (the row is coded by a memory
    for another account, so the person decides between updating it and changing just this line; nothing is made until
    called again with replaces), or "refused" (why, in a sentence). With replaces, the memory that codes the row is
    updated: the new one matches what it matched (_update). Nothing is made unless it is remembered."""
    words = words_of(words)
    try:
        if replaces is None:
            found = offer(store, client_id, row_id, account_code, words)
            if found.refused and not words:
                return {"status": "refused", "why": found.refused}
            current = found.current
            if current and current.account_code == account_code:
                return {"status": "refused", "why": f"{current.description} already codes this line to "
                                                    f"{found.account_name}."}
            if current:
                return {"status": "ask", "memory_id": current.id,
                        "note": f"{current.description} already codes this line to {current.account_name}. Ask "
                                "the person: update the memory to the new account, or change just this line? To "
                                f"update it, call again with replaces={current.id}; for just this line, use "
                                "edit_row."}
            draft = MemoryDraft(payee=found.payee, words=words, direction=found.direction, account_code=account_code,
                                how="chat", made_by="user", from_row=row_id,
                                bank_account=None if found.payee else found.bank_account)
            lines = found.lines
        else:
            draft, lines = _update(store, client_id, row_id, account_code, words, replaces)
        made = make(store, client_id, draft)
    except InvalidInput as e:
        return {"status": "refused", "why": str(e)}
    banks = bank_names(store, client_id)
    records.add_change(ChangeDraft(client_id=client_id, year_start=None, actor="user", kind="memory_made",
                                   row_ids=[row_id], in_chat=True, summary=_logged(made, reason, banks)))
    return {"status": "remembered", "memory_id": made.id, "summary": summary("Remembered", made, banks),
            "note": f"Remembered. It will recode {_lines(lines)} of this client's open years "
                    f"to {_account_name(account_code)}." + (f" It takes the place of memory {replaces}." if replaces
                                                             else "")}
