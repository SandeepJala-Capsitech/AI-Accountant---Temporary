"""The coding memory through the real app, on the accountants' workbooks (saved data only, no model calls).

For each company: a fresh throwaway MongoDB database (memtest_<slug>, dropped at the end) holding a client set up from
its client.json (bank accounts with their app codes and names, owners, VAT, business type, related companies, nature of
business, first year end = the workbook's year end, ai_review off) through ledger.add_client, as the clients page
adds one; every scored line (but "not found in the app") saved as a statement row on its bank's upload (date,
description, counterparty, direction, gross, account_code = the run's `coded`, document_type "statement"), one upload
per bank, as the tests save rows (tests/helpers.add_rows). Then:

1. "before": books.ledger for the year, the app's books with no memories, after its own matching.
2. A person plays through the first three months (lines dated before year_start plus three calendar months, on the
   same day), in date order. For each line whose account in the ledger as it is then differs from the accountant's
   (`expected` non-empty, verdict not "accountant left in Suspense"), the person codes it (ledger.change_row with
   RowPatch(account_code=expected), as the row's Edit sends it), then the page asks remembering.offer for that account
   and answers as RememberPrompt.tsx would:
   - the offer raises InvalidInput (an account no memory keeps, as a bank or card): the page asks nothing
     (`not_offered`);
   - `current` is a memory for this account: nothing asked (`already`);
   - `current` is a memory for another account: "Just this line" (`just_this_line`, the conflicts), every time, even
     where the prompt also offers "Forget this memory" (from the memory's second override: `forget_offered` counts
     those conflicts), so the figures show the worst case;
   - `refused` with no word choices: "Just this once" (`refused_offer`);
   - `refused` with word choices: the page chooses none; the person here takes the first choice, a stand-in for a
     person's own pick (the offer ranks first the words that split the payee's lines by their account), its narrowed
     offer asked, then Always (`with_words`);
   - otherwise Always for the whole payee (`memories`).
   Always makes the memory as the page's draftFrom builds it (payee as offered, the words, the offer's direction, the
   account, how "correction", from_row the line, and for a rule on words alone the line's bank or card) through
   remembering.make with made_by "user", as POST /memories does, and the page reloads the year (books.ledger).
3. "after": books.ledger again. The later lines (dated on or after the cut, same filter) are scored: before and after
   are the share whose ledger account is the accountant's; fixed, worse and changed; remembered (lines a memory
   codes, remembered_by); knock_on, later lines whose account changed with no memory coding them (an effect through
   matching's other rules), with the issue codes that appeared and went. knock_on_first counts the same among the
   first months' lines the person didn't touch (remembered_first: those a memory coded).

The routes' after-tasks (the change log and upkeep.after_change: questions, posting) are not run: they record and
post, but change no row's account, so the ledger is the same with or without them.

What it does not test: no receipts or invoices (no document matching), no opening balances (so the HMRC
opening-balance pins don't apply), no statement balances; payees as the earlier run named them (the run's
counterparty, sometimes none); the person always picks the first word choice when only words can be remembered,
never narrows a payee rule that could be made whole, and never forgets or updates a memory.

Every model call is refused (ModelClient._request raises ModelCalled, and OPENROUTER_BASE_URL points nowhere): one
stops the run.

Each correction is timed whole (change_row, the offer, and after Always the memory and one reload of the year): what a
person waits for. The ledger is worked out once to start, then only after a change (change_row answers with it, and
the page reloads it once after Always); a line already on the accountant's account costs nothing. With --out, the
tables are written after each company and a progress log (memory-in-app.progress.log) says every 25 corrections how
far the person is.

    python -m eval.memory_in_app eval/private/workbooks [slug ...] [--mongodb-uri URI] [--out DIR]

Slugs run in the order given.
"""
from __future__ import annotations

import argparse
import calendar
import datetime as dt
import json
import os
import sys
import time
import traceback
from collections import Counter
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Callable, Optional

os.environ["OPENROUTER_BASE_URL"] = "http://127.0.0.1:9/none"   # nothing here should need the model

from ledgersync import books, ledger, memory, model_client, remembering   # noqa: E402
from ledgersync.errors import InvalidInput, LedgerSyncError   # noqa: E402
from ledgersync.models import (BankAccount, ClientFields, Ledger, Memory, MemoryDraft, Owner,   # noqa: E402
                               RememberOffer, RowPatch, Transaction)
from ledgersync.store_mongo import MongoStore   # noqa: E402

SKIPPED = {"accountant left in Suspense", "not found in the app"}
NOT_LOADED = {"not found in the app"}
URI = "mongodb://127.0.0.1:27091"
PREFIX = "memtest_"


class ModelCalled(RuntimeError):
    """Something asked the model: this test must not."""


@contextmanager
def no_model():
    """Refuses every model call while the block runs."""
    was = model_client.ModelClient._request

    def refuse(self, method, path, payload, timeout):
        raise ModelCalled(f"the model was called: {method} {path}")

    model_client.ModelClient._request = refuse
    try:
        yield
    finally:
        model_client.ModelClient._request = was


@dataclass
class Report:
    slug: str = ""
    lines_later: int = 0
    before: float = 0.0
    after: float = 0.0
    changed: int = 0
    fixed: int = 0
    worse: int = 0
    remembered: int = 0
    knock_on: int = 0
    knock_on_first: int = 0
    remembered_first: int = 0
    # What the person did and saw in the first months
    lines_first: int = 0
    touched: int = 0            # first-month lines the person coded
    refused_change: int = 0     # the app refused the account
    not_offered: int = 0        # the offer refused (an account no memory keeps): nothing asked
    already: int = 0
    just_this_line: int = 0
    forget_offered: int = 0     # conflicts where the prompt also offered "Forget this memory"
    refused_offer: int = 0
    with_words: int = 0
    memories: int = 0
    make_refused: int = 0
    active_memories: int = 0
    # Like for like with the learning test: later lines it scores (not coded to one of the client's banks)
    like_later: int = 0
    like_before: float = 0.0
    like_after: float = 0.0
    learn_before: float = 0.0   # the learning test's own figures for the company
    learn_after: float = 0.0
    ledger_vs_coded: int = 0    # later scored lines whose "before" ledger account isn't the run's coded one
    # Timings (seconds)
    seconds_before: float = 0.0
    seconds_after: float = 0.0
    seconds_reloads: list = field(default_factory=list)
    seconds_changes: list = field(default_factory=list)
    seconds_offers: list = field(default_factory=list)
    seconds_makes: list = field(default_factory=list)
    seconds_corrections: list = field(default_factory=list)   # each correction's whole wait: change, offer, Always
    seconds_total: float = 0.0
    # Detail
    changed_lines: list = field(default_factory=list)
    first_changed: list = field(default_factory=list)
    made: list = field(default_factory=list)
    answers: list = field(default_factory=list)
    findings: list = field(default_factory=list)
    reasons: dict = field(default_factory=dict)
    vs_learning: list = field(default_factory=list)   # later lines right in one test and not the other
    per_line: list = field(default_factory=list)      # the later lines' accounts (not written out)


def _date(text: str) -> dt.date:
    d, m, y = text.split("/")
    return dt.date(int(y), int(m), int(d))


def _add_months(d: dt.date, n: int) -> dt.date:
    """The same day n months on (the month's last day when it has no such day), as eval.memory_learning has it."""
    i = d.month - 1 + n
    year, month = d.year + i // 12, i % 12 + 1
    return dt.date(year, month, min(d.day, calendar.monthrange(year, month)[1]))


def _amount(text) -> Decimal:
    return Decimal(str(text or "0").replace(",", "") or "0")


def transaction(line: dict) -> Transaction:
    """A scored line as a statement row: the run's coding, its payee and its direction."""
    out = _amount(line.get("paid_out"))
    return Transaction(date=_date(line["date"]), description=line.get("description") or "",
                       counterparty=line.get("counterparty") or None, direction="out" if out else "in",
                       gross=out or _amount(line.get("paid_in")), account_code=line["coded"],
                       document_type="statement")


def scorable(line: dict) -> bool:
    return bool(line.get("expected")) and line.get("verdict") not in SKIPPED


def client_fields(client: dict) -> ClientFields:
    """The client as a person would add it from its client.json."""
    owners = [Owner(name=o["name"]) for o in client.get("owners", [])]
    return ClientFields(
        name=client["name"], business_type=client["business_type"],
        contact_name=owners[0].name if owners else "Bookkeeper",
        first_year_end=dt.date.fromisoformat(client["year_end"]),
        vat_registered=bool(client.get("vat_registered")),
        vat_from=dt.date.fromisoformat(client["vat_from"]) if client.get("vat_from") else None,
        bank_accounts=[BankAccount(code=b["app_code"], name=b["name"], kind=b["kind"])
                       for b in client["bank_accounts"]],
        owners=owners, ai_review="off", related_companies=list(client.get("related_companies") or []),
        nature_of_business=client.get("nature_of_business") or "")


def load(store: MongoStore, client: dict, lines: list[dict]) -> tuple[int, list[Optional[int]]]:
    """Adds the client and saves its lines, one upload per bank (in the order they are listed); the client's id and
    each line's row id (None for a line not loaded)."""
    made = ledger.add_client(store, client_fields(client))
    codes = {b["key"]: b["app_code"] for b in client["bank_accounts"]}
    by_bank: dict[str, list[int]] = {}
    for k, line in enumerate(lines):
        if line.get("verdict") not in NOT_LOADED:
            by_bank.setdefault(line["account"], []).append(k)
    ids: list[Optional[int]] = [None] * len(lines)
    for key, ks in by_bank.items():
        upload = store.add_upload(made.id, f"{key}.csv", "table", [transaction(lines[k]) for k in ks],
                                  bank_account=codes[key])
        rows = [r for r in store.rows(made.id) if r.upload_id == upload]
        for k, row in zip(ks, rows):   # saved in the order sent
            ids[k] = row.id
    return made.id, ids


def draft_from(offer: RememberOffer, row_id: int, how: str, words: list[str]) -> MemoryDraft:
    """The memory Always makes, as frontend/src/lib/remember.ts draftFrom builds it (a rule on words alone kept for the
    row's bank or card), with the maker POST /memories sets."""
    return MemoryDraft(payee=offer.payee, words=tuple(words), direction=offer.direction,
                       account_code=offer.account_code, how=how, from_row=row_id, made_by="user",
                       bank_account=None if offer.payee else offer.bank_account)


def _timed(seconds: list, f, *args, **kwargs):
    t = time.perf_counter()
    try:
        return f(*args, **kwargs)
    finally:
        seconds.append(time.perf_counter() - t)


def _way(direction) -> str:
    """A direction as text ("out", "in", "either")."""
    return "either" if direction is None else getattr(direction, "value", direction)


def _codes(issues) -> Counter:
    return Counter(i.code for i in issues)


def _diff(was, now) -> tuple[list[str], list[str]]:
    """The issue codes that appeared and went between two versions of a row."""
    a, b = _codes(was.issues), _codes(now.issues)
    return sorted((b - a).elements()), sorted((a - b).elements())


def _note(slug, line, was, now, memories: dict[int, Memory], kind: str, names: Optional[dict] = None) -> dict:
    appeared, went = _diff(was, now)
    found = memories.get(now.remembered_by) if now.remembered_by is not None else None
    return {"slug": slug, "date": line["date"], "description": line.get("description"),
            "counterparty": line.get("counterparty"), "direction": _way(now.direction), "gross": str(now.gross),
            "before": was.account_code, "after": now.account_code, "expected": line["expected"],
            "outcome": kind, "remembered_by": now.remembered_by,
            "memory": (f"{memory.describe(found, names)} ({_way(found.direction)}) -> {found.account_code}"
                       if found else None),
            "issues_appeared": appeared, "issues_went": went,
            "messages_appeared": [i.message for i in now.issues if i.code in appeared and i.code != "remembered"]}


PROGRESS_EVERY = 25   # corrections between two lines of the progress log
OFTEN = 2             # overrides from which the prompt offers "Forget this memory" (remember.ts overriddenOften)


def play(store: MongoStore, client_id: int, year_start: dt.date, lines: list[dict], ids: list[Optional[int]],
         cut: dt.date, report: Report, start: Ledger, progress: Optional[Callable[[str], None]] = None) -> set[int]:
    """The person's first months, as the module docstring says, from the year's ledger as it starts (start); the
    places (in lines) of the lines they coded. The ledger is worked out again only after a change: change_row answers
    with the year's ledger, and the page reloads it once after Always. progress, if given, is told every
    PROGRESS_EVERY corrections how far the person is."""
    first = sorted((k for k, x in enumerate(lines) if ids[k] is not None and scorable(x) and _date(x["date"]) < cut),
                   key=lambda k: (_date(lines[k]["date"]), k))
    report.lines_first = len(first)
    current = {r.id: r for r in start.transactions}
    touched: set[int] = set()
    reasons: dict[str, Counter] = {"refused_change": Counter(), "not_offered": Counter(), "refused_offer": Counter(),
                                   "make_refused": Counter()}
    began = time.perf_counter()
    for walked, k in enumerate(first, 1):
        line, row_id = lines[k], ids[k]
        expected = line["expected"]
        if current[row_id].account_code == expected:
            continue
        if progress and report.answers and len(report.answers) % PROGRESS_EVERY == 0:
            progress(f"{report.slug}: {len(report.answers)} corrections, first-month line {walked}/{len(first)}, "
                     f"{report.memories + report.with_words} memories, {time.perf_counter() - began:.0f}s; mean "
                     f"change {_mean(report.seconds_changes):.2f}s, offer {_mean(report.seconds_offers):.2f}s, "
                     f"reload {_mean(report.seconds_reloads):.2f}s, correction "
                     f"{_mean(report.seconds_corrections):.2f}s")
        answer = {"date": line["date"], "description": line.get("description"),
                  "counterparty": line.get("counterparty"), "was": current[row_id].account_code,
                  "expected": expected}
        report.answers.append(answer)
        current = _correct(store, client_id, year_start, line, row_id, answer, current, touched, k, reasons, report)
    report.reasons = {name: dict(c) for name, c in reasons.items() if c}
    return touched


def _correct(store: MongoStore, client_id: int, year_start: dt.date, line: dict, row_id: int, answer: dict,
             current: dict, touched: set[int], k: int, reasons: dict, report: Report) -> dict:
    """One correction, timed whole: the person codes the line, then answers the offer as the page asks it. The ledger
    as it is afterwards, by row id."""
    t = time.perf_counter()
    try:
        return _answer(store, client_id, year_start, line, row_id, answer, current, touched, k, reasons, report)
    finally:
        report.seconds_corrections.append(time.perf_counter() - t)


def _answer(store: MongoStore, client_id: int, year_start: dt.date, line: dict, row_id: int, answer: dict,
            current: dict, touched: set[int], k: int, reasons: dict, report: Report) -> dict:
    """The correction's steps (_correct)."""
    expected = line["expected"]
    try:
        changed = _timed(report.seconds_changes, ledger.change_row, store, client_id, row_id,
                         RowPatch(account_code=expected))
    except LedgerSyncError as e:
        report.refused_change += 1
        reasons["refused_change"][str(e)] += 1
        answer["answer"] = f"refused_change: {e}"
        return current
    except ModelCalled:
        raise
    except Exception as e:   # a crash is a finding: recorded, and the person carries on
        report.findings.append({"where": "change_row", "line": answer, "error": repr(e),
                                "trace": traceback.format_exc(limit=6)})
        answer["answer"] = f"crash: {e!r}"
        return current
    touched.add(k)
    current = {r.id: r for r in changed.transactions}
    try:
        offer = _timed(report.seconds_offers, remembering.offer, store, client_id, row_id, expected)
    except InvalidInput as e:   # the page asks nothing
        report.not_offered += 1
        reasons["not_offered"][str(e)] += 1
        answer["answer"] = f"not_offered: {e}"
        return current
    except ModelCalled:
        raise
    except Exception as e:
        report.findings.append({"where": "offer", "line": answer, "error": repr(e),
                                "trace": traceback.format_exc(limit=6)})
        answer["answer"] = f"crash: {e!r}"
        return current
    answer["offer"] = {"payee": offer.payee, "refused": offer.refused, "words_choices": offer.words_choices,
                       "lines": offer.lines, "from_accounts": [(a.code, a.lines) for a in offer.from_accounts],
                       "current": offer.current and offer.current.description,
                       "overridden": offer.current and offer.current.overridden}
    if offer.current and offer.current.account_code == offer.account_code:
        report.already += 1
        answer["answer"] = "already"
        return current
    if offer.current:   # the person keeps the memory, even when the prompt offers to forget it (the worst case)
        report.just_this_line += 1
        report.forget_offered += offer.current.overridden >= OFTEN
        answer["answer"] = (f"just_this_line (memory {offer.current.description} -> "
                            f"{offer.current.account_code})")
        return current
    if offer.refused and not offer.words_choices:
        report.refused_offer += 1
        reasons["refused_offer"][offer.refused] += 1
        answer["answer"] = f"refused_offer: {offer.refused}"
        return current
    # The page chooses no word; the first choice stands in for the person's own pick.
    words = list(offer.words_choices[0]) if offer.refused else []
    narrowed = offer
    if words:   # the page counts the narrower rule before Always can be pressed
        try:
            narrowed = _timed(report.seconds_offers, remembering.offer, store, client_id, row_id, expected,
                              tuple(words))
            answer["narrowed_lines"] = narrowed.lines
        except LedgerSyncError as e:   # the page shows the error; Always stays disabled
            report.findings.append({"where": "narrowed offer", "line": answer, "error": repr(e)})
            answer["answer"] = f"narrowed offer refused: {e}"
            return current
    try:
        made = _timed(report.seconds_makes, remembering.make, store, client_id,
                      draft_from(offer, row_id, "correction", words))
    except LedgerSyncError as e:
        report.make_refused += 1
        reasons["make_refused"][str(e)] += 1
        answer["answer"] = f"make_refused: {e}"
        return current
    if words:
        report.with_words += 1
    else:
        report.memories += 1
    said = memory.describe(made, offer.bank_name and {offer.bank_account: offer.bank_name})
    answer["answer"] = f"always: {said} ({_way(made.direction)}) -> {made.account_code}"
    report.made.append({"id": made.id, "memory": said, "direction": _way(made.direction),
                        "account": made.account_code, "from": line.get("description"), "date": line["date"],
                        "offer_lines": narrowed.lines,   # the offer it was made from: the narrowed one for words
                        "offer_from": [(a.code, a.lines) for a in narrowed.from_accounts]})
    return {r.id: r for r in _timed(report.seconds_reloads, books.ledger, store, client_id,
                                    year_start).transactions}


def score(slug: str, lines: list[dict], ids: list[Optional[int]], before: dict, after: dict, memories: dict,
          cut: dt.date, touched: set[int], banks: set[str], report: Report, names: Optional[dict] = None) -> None:
    """Scores the later lines (and the first months' lines the person didn't touch) between the two ledgers, by row
    id: see the module docstring. names: the client's bank and card names by code, naming a memory's bank."""
    later = [k for k, x in enumerate(lines) if ids[k] is not None and scorable(x) and _date(x["date"]) >= cut]
    report.lines_later = len(later)
    right_before = right_after = like_before = like_after = 0
    for k in later:
        x, was, now = lines[k], before[ids[k]], after[ids[k]]
        expected = x["expected"]
        right_before += was.account_code == expected
        right_after += now.account_code == expected
        report.ledger_vs_coded += was.account_code != x["coded"]
        if x["coded"] not in banks:
            report.like_later += 1
            like_before += was.account_code == expected
            like_after += now.account_code == expected
        if now.remembered_by is not None:
            report.remembered += 1
        report.per_line.append({"k": k, "before": was.account_code, "after": now.account_code,
                                "remembered_by": now.remembered_by})
        if now.account_code == was.account_code:
            continue
        report.changed += 1
        kind = ("fixed" if now.account_code == expected else "worse" if was.account_code == expected
                else "still wrong")
        report.fixed += kind == "fixed"
        report.worse += kind == "worse"
        note = _note(slug, x, was, now, memories, kind, names)
        note["knock_on"] = now.remembered_by is None
        report.knock_on += note["knock_on"]
        report.changed_lines.append(note)
    if later:
        report.before, report.after = right_before / len(later), right_after / len(later)
    if report.like_later:
        report.like_before, report.like_after = like_before / report.like_later, like_after / report.like_later
    for k, x in enumerate(lines):
        if ids[k] is None or k in touched or _date(x["date"]) >= cut:
            continue
        was, now = before[ids[k]], after[ids[k]]
        if was.account_code == now.account_code:
            continue
        note = _note(slug, x, was, now, memories, "fixed" if now.account_code == x.get("expected") else
                     "worse" if was.account_code == x.get("expected") else "still wrong", names)
        note["scored"] = scorable(x)
        note["knock_on"] = now.remembered_by is None
        report.first_changed.append(note)
        if now.remembered_by is None:
            report.knock_on_first += 1
        else:
            report.remembered_first += 1


def run(store: MongoStore, client: dict, lines: list[dict], slug: str = "", first_months: int = 3,
        progress: Optional[Callable[[str], None]] = None) -> Report:
    """The whole test for one company on the store's (empty) database: see the module docstring."""
    report = Report(slug=slug)
    started = time.perf_counter()
    year_start = dt.date.fromisoformat(client["year_start"])
    client_id, ids = load(store, client, lines)
    cut = _add_months(year_start, first_months)
    # The app's year that holds the workbook's first day: the app's own year arithmetic may start it another day
    held = next((y for y in books.years_of(store, client_id, dt.date.today()) if y.start <= year_start <= y.end),
                None)
    if held is None:
        raise ValueError(f"{slug}: no year of the client holds {year_start}")
    if held.start != year_start:
        report.findings.append({"where": "years", "error": f"the app's year runs {held.start} to {held.end}; the "
                                                            f"workbook's {year_start} to {client['year_end']}"})
    year_start = held.start
    t = time.perf_counter()
    before = books.ledger(store, client_id, year_start)
    report.seconds_before = time.perf_counter() - t
    touched = play(store, client_id, year_start, lines, ids, cut, report, before, progress)
    t = time.perf_counter()
    after = books.ledger(store, client_id, year_start)
    report.seconds_after = time.perf_counter() - t
    report.active_memories = len(memory.in_force(after.client.memories))
    memories = {m.id: m for m in after.client.memories}
    banks = {b["app_code"] for b in client["bank_accounts"]}
    names = {b["app_code"]: b["name"] for b in client["bank_accounts"]}
    score(slug, lines, ids, {r.id: r for r in before.transactions}, {r.id: r for r in after.transactions},
          memories, cut, touched, banks, report, names)
    report.touched = len(touched)
    for m in report.made:   # how many of the year's lines each memory codes at the end, and the later lines' fate
        m["codes_lines"] = sum(1 for r in after.transactions if r.remembered_by == m["id"])
        later = [(lines[x["k"]]["expected"], x) for x in report.per_line if x["remembered_by"] == m["id"]]
        m["later"] = dict(Counter("right already" if x["before"] == e == x["after"] else "fixed" if x["after"] == e
                                  else "worse" if x["before"] == e else "still wrong" for e, x in later))
    report.seconds_total = time.perf_counter() - started
    return report


def versus_learning(client: dict, lines: list[dict], report: Report, first_months: int = 3) -> list[dict]:
    """The later lines this test and the learning test (eval.memory_learning, its memories made as it makes them)
    disagree on, right in one and not the other, with each's account and memory: what explains the difference in
    their figures. The learning test leaves lines the run coded to one of the client's banks alone (transfers)."""
    from eval import memory_learning as learning
    settings = learning.settings_for(client)
    start = dt.date.fromisoformat(client["year_start"])
    cut = _add_months(start, first_months)
    first = [x for x in lines if scorable(x) and _date(x["date"]) < cut]
    kept: list[Memory] = []
    for draft in learning._drafts(first):
        try:
            memory.check(draft, settings)
        except InvalidInput:
            continue
        kept.append(Memory(**draft.model_dump(), id=len(kept) + 1,
                           made_at=(dt.datetime(2000, 1, 1) + dt.timedelta(seconds=len(kept) + 1)).isoformat()))
    made = {m["id"]: m for m in report.made}
    out = []
    for x in report.per_line:
        line = lines[x["k"]]
        expected = line["expected"]
        if line["coded"] in settings.bank_accounts:
            theirs, found = line["coded"], None
        else:
            found = memory.pick(kept, learning._transaction(line))
            theirs = found.account_code if found else line["coded"]
        if (theirs == expected) == (x["after"] == expected):
            continue
        mine = made.get(x["remembered_by"])
        out.append({"slug": report.slug, "date": line["date"], "description": line.get("description"),
                    "counterparty": line.get("counterparty"), "expected": expected, "coded": line["coded"],
                    "ledger_before": x["before"], "in_app": x["after"], "learning": theirs,
                    "right_in": "app" if x["after"] == expected else "learning",
                    "app_memory": f"{mine['memory']} ({mine['direction']}) -> {mine['account']}" if mine else None,
                    "learning_memory": (f"{memory.describe(found)} ({_way(found.direction)}) -> {found.account_code}"
                                        if found else None),
                    "transfer": line["coded"] in settings.bank_accounts})
    return out


def run_company(folder: Path, uri: str = URI, first_months: int = 3,
                progress: Optional[Callable[[str], None]] = None) -> Report:
    """One company's test on its own throwaway database, memtest_<slug>, dropped at the end."""
    from pymongo import MongoClient
    slug = folder.name
    client = json.loads((folder / "client.json").read_text())
    lines = json.loads((folder / "scored_lines.json").read_text())["lines"]
    name = PREFIX + "".join(c if c.isalnum() else "_" for c in slug)
    mongo = MongoClient(uri, maxPoolSize=5)
    try:
        mongo.drop_database(name)   # fresh, if a run before was stopped
        store = MongoStore(uri, name, client=mongo)
        report = run(store, client, lines, slug, first_months, progress)
        try:   # the learning test's own figures, for the table
            from eval.memory_learning import learn, settings_for
            learned = learn(lines, dt.date.fromisoformat(client["year_start"]), settings_for(client), first_months,
                            slug=slug)
            report.learn_before, report.learn_after = learned.before, learned.after
            report.vs_learning = versus_learning(client, lines, report, first_months)
        except Exception as e:   # noqa: BLE001 - only for the comparison
            report.findings.append({"where": "learning test", "error": repr(e), "trace": traceback.format_exc()})
        return report
    finally:
        mongo.drop_database(name)
        mongo.close()


def _mean(xs) -> float:
    return sum(xs) / len(xs) if xs else 0.0


def total(reports: list[Report]) -> Report:
    t = Report(slug="TOTAL")
    for r in reports:
        for f in ("lines_later", "changed", "fixed", "worse", "remembered", "knock_on", "knock_on_first",
                  "remembered_first", "lines_first", "touched", "refused_change", "not_offered", "already",
                  "just_this_line", "forget_offered", "refused_offer", "with_words", "memories", "make_refused",
                  "active_memories",
                  "like_later", "ledger_vs_coded"):
            setattr(t, f, getattr(t, f) + getattr(r, f))
        t.before += r.before * r.lines_later
        t.after += r.after * r.lines_later
        t.like_before += r.like_before * r.like_later
        t.like_after += r.like_after * r.like_later
        t.seconds_total += r.seconds_total
    if t.lines_later:
        t.before /= t.lines_later
        t.after /= t.lines_later
    if t.like_later:
        t.like_before /= t.like_later
        t.like_after /= t.like_later
    return t


def _md(rows) -> str:
    return "\n".join("| " + " | ".join(str(c) for c in row) + " |" for row in [rows[0], ("---",) * len(rows[0]),
                                                                              *rows[1:]])


def table(reports: list[Report], learned_total: Optional[tuple[float, float]] = None) -> str:
    """Two markdown tables: the later months' results, and what the person did and saw, with timings."""
    t = total(reports)
    if learned_total:
        t.learn_before, t.learn_after = learned_total
    head = ("company", "later", "learning test", "before", "after", "fixed", "worse", "changed", "remembered",
            "knock_on", "knock_on_first", "like-for-like later", "like before", "like after")
    rows = [head] + [(r.slug, r.lines_later, f"{r.learn_before:.1%} → {r.learn_after:.1%}", f"{r.before:.1%}",
                      f"{r.after:.1%}", r.fixed, r.worse, r.changed, r.remembered, r.knock_on, r.knock_on_first,
                      r.like_later, f"{r.like_before:.1%}", f"{r.like_after:.1%}") for r in [*reports, t]]
    head2 = ("company", "first-month lines", "coded by the person", "Always (payee)", "Always (words)",
             "refused", "conflicts", "forget offered", "already", "not offered", "change refused", "active memories",
             "ledger before s", "ledger after s", "change s (mean/max)", "offer s (mean/max)",
             "reload s (mean/max)", "correction s (mean/max)", "total s")

    def spread(xs):
        return f"{_mean(xs):.2f}/{max(xs, default=0):.2f}"
    rows2 = [head2] + [(r.slug, r.lines_first, r.touched, r.memories, r.with_words, r.refused_offer,
                        r.just_this_line, r.forget_offered, r.already, r.not_offered, r.refused_change,
                        r.active_memories,
                        f"{r.seconds_before:.2f}", f"{r.seconds_after:.2f}", spread(r.seconds_changes),
                        spread(r.seconds_offers), spread(r.seconds_reloads), spread(r.seconds_corrections),
                        f"{r.seconds_total:.0f}") for r in reports]
    rows2.append(("TOTAL", t.lines_first, t.touched, t.memories, t.with_words, t.refused_offer, t.just_this_line,
                  t.forget_offered, t.already, t.not_offered, t.refused_change, t.active_memories, "", "", "", "",
                  "", "",
                  f"{t.seconds_total:.0f}"))
    return _md(rows) + "\n\n" + _md(rows2)


def details(reports: list[Report]) -> str:
    """The worse lines by memory, every knock-on, and the findings, in words."""
    out = []
    for r in reports:
        by_memory: dict = {}
        for x in r.changed_lines:
            if x["outcome"] == "worse":
                by_memory.setdefault(x["memory"] or "(no memory: knock-on)", []).append(x)
        for name, xs in by_memory.items():
            out.append(f"worse: {r.slug}: {name}: {len(xs)} lines, e.g. {xs[0]['date']} {xs[0]['description']!r} "
                       f"expected {xs[0]['expected']}, before {xs[0]['before']}, after {xs[0]['after']}")
        for x in r.changed_lines + r.first_changed:
            if x["knock_on"]:
                out.append(f"knock-on: {r.slug}: {x['date']} {x['description']!r} ({x['counterparty']}) "
                           f"{x['before']} -> {x['after']} expected {x['expected']} [{x['outcome']}] "
                           f"appeared {x['issues_appeared']} went {x['issues_went']}")
        for f in r.findings:
            out.append(f"finding: {r.slug}: {f['where']}: {f['error']}")
        for name, reasons in r.reasons.items():
            for why, n in reasons.items():
                out.append(f"{name}: {r.slug}: {n} x {why}")
    return "\n".join(out)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("root", type=Path)
    parser.add_argument("slugs", nargs="*")
    parser.add_argument("--mongodb-uri", default=os.environ.get("MEMTEST_MONGODB_URI", URI))
    parser.add_argument("--out", type=Path, help="folder for memory-in-app.json and memory-in-app.txt")
    args = parser.parse_args(argv)
    folders = sorted(p for p in args.root.iterdir() if (p / "scored_lines.json").exists()
                     and (not args.slugs or p.name in args.slugs))
    if args.slugs:   # in the order given, so the biggest can go last
        folders.sort(key=lambda p: args.slugs.index(p.name))
    if args.out:
        args.out.mkdir(parents=True, exist_ok=True)
    log = (args.out / "memory-in-app.progress.log") if args.out else None

    def progress(said: str) -> None:
        stamped = f"{dt.datetime.now():%H:%M:%S} {said}"
        print(stamped, file=sys.stderr, flush=True)
        if log:
            with log.open("a") as f:
                f.write(stamped + "\n")

    reports, text = [], ""
    with no_model():
        for folder in folders:
            progress(f"{folder.name}: started")
            reports.append(run_company(folder, args.mongodb_uri, progress=progress))
            r = reports[-1]
            progress(f"{r.slug}: done in {r.seconds_total:.0f}s: {r.before:.1%} -> {r.after:.1%}, worse {r.worse}, "
                     f"knock_on {r.knock_on}, memories {r.memories}+{r.with_words}, "
                     f"{len(r.answers)} corrections")
            text = write(reports, args.root, args.out)   # after each company, so a long run can be read as it goes
    print(text)
    return 0


def write(reports: list[Report], root: Path, out: Optional[Path]) -> str:
    """The tables and details for the reports so far, written to out (memory-in-app.txt and .json) if given."""
    learned_total = None
    try:   # the learning test's own lines_later differ (it leaves transfers out): weighted by its own counts
        from eval.memory_learning import learn_folder
        learned = [x for x in learn_folder(root) if x.slug in {r.slug for r in reports}]
        m = sum(x.lines_later for x in learned)
        learned_total = (sum(x.before * x.lines_later for x in learned) / m,
                         sum(x.after * x.lines_later for x in learned) / m) if m else None
    except Exception:   # noqa: BLE001 - only for the comparison
        learned_total = None
    text = table(reports, learned_total) + "\n\n" + details(reports)
    if out:
        (out / "memory-in-app.txt").write_text(text + "\n")
        (out / "memory-in-app.json").write_text(json.dumps({
            "changed_later_lines": [x for r in reports for x in r.changed_lines],
            "changed_first_lines": [x for r in reports for x in r.first_changed],
            "versus_learning": [x for r in reports for x in r.vs_learning],
            "companies": [{k: v for k, v in asdict(r).items()
                           if k not in ("changed_lines", "first_changed", "vs_learning", "per_line")}
                          for r in reports],
        }, indent=1, default=str))
    return text


if __name__ == "__main__":
    sys.exit(main())
