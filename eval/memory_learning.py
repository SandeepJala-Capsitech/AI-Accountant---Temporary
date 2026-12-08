"""The learning test for coding memories, on the accountants' workbooks (saved data only, no model calls).

For each company, the lines of its first months (those before year_start plus three calendar months, on the same day)
where the app coded differently from the accountant are taken as if a person had corrected them with "Always". A
memory takes its line's direction, so a payee's receipts and payments are learned apart. For each payee and direction
whose lines the app got wrong: one payee memory to the accountant's account when the accountant used one account for
all of that payee's lines; when the accountant used several, payee + words memories, one per account, with the words
that tell that account's lines apart (none: no memory, as a person wouldn't say "always" for a payee they code two
ways). The later months are then scored with and without the memories. Input:
eval/private/workbooks/<slug>/{client.json, scored_lines.json}.

What it does not simulate: lines with no counterparty make no memories (the pages' words-only rules are not
simulated); matching's own exclusions for till lines and a person's choices are ignored, so every later line a memory
matches takes its account. Later lines the app coded to one of the client's own bank accounts are transfers; matching
protects those from memories when both statements show them (paired), so they are left out and counted as
skipped_transfers (a one-sided transfer isn't protected in the app, so this is a little kind to memories).

The company's settings carry its banks' codes but not their names (settings_for), so memory.check's refusal of a
payee that is the client's own bank or card provider ("REVOLUT" for a client banking with Revolut) doesn't apply here,
as it does in the app (eval.memory_in_app): with the names it would also refuse 2102's "revolut" (in) and 4green1red's
"tide" (in). Generic banking names ("bank") are refused here as in the app.

changed_without_memory is 0 by construction (a line no memory matches keeps the app's account), so it checks the
harness, not the app. What a memory does to a line through matching's other rules (HMRC, unmatched transfers, VAT) is
not measured here. Separately, re-matching all 13 companies offline with no memories changed nothing.

    python -m eval.memory_learning eval/private/workbooks
"""
from __future__ import annotations

import datetime as dt
import calendar
import json
import sys
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

from ledgersync import memory
from ledgersync.errors import InvalidInput
from ledgersync.models import BusinessSettings, Memory, MemoryDraft, Transaction

SKIPPED = {"accountant left in Suspense", "not found in the app"}


@dataclass
class Report:
    slug: str = ""
    lines_later: int = 0
    before: float = 0.0
    after: float = 0.0
    changed: int = 0
    fixed: int = 0
    worse: int = 0
    changed_without_memory: int = 0
    memories: int = 0
    refused: int = 0
    skipped_transfers: int = 0
    worse_lines: tuple = ()


def _date(text: str) -> dt.date:
    d, m, y = text.split("/")
    return dt.date(int(y), int(m), int(d))


def _add_months(d: dt.date, n: int) -> dt.date:
    """The same day n months on (the month's last day when it has no such day: 31 Jan + 1 month is 28 or 29 Feb)."""
    i = d.month - 1 + n
    year, month = d.year + i // 12, i % 12 + 1
    return dt.date(year, month, min(d.day, calendar.monthrange(year, month)[1]))


def _amount(text) -> Decimal:
    return Decimal(str(text or "0").replace(",", "") or "0")


def _transaction(line: dict) -> Transaction:
    out = _amount(line.get("paid_out"))
    return Transaction(date=_date(line["date"]), description=line.get("description") or "",
                       counterparty=line.get("counterparty") or None,
                       direction="out" if out else "in", gross=out or _amount(line.get("paid_in")),
                       document_type="statement", account_code=line["coded"])


def _drafts(first: list[dict]) -> list[MemoryDraft]:
    """The memories a person would make from the first months' lines: see the module docstring. Words for an account
    are those (memory.choice_words, without the payee's own words) that all of its lines hold and none of the payee's
    lines for other accounts do, the two longest, since one example line alone can't say which words matter."""
    by_payee: dict[tuple[str, str], list[dict]] = {}
    for line in first:
        key = memory.payee_key(line.get("counterparty"))
        if key:
            by_payee.setdefault((key, _transaction(line).direction), []).append(line)
    drafts = []
    for (key, direction), lines in by_payee.items():
        wrong = [x for x in lines if x["coded"] != x["expected"]]
        if not wrong:
            continue
        accounts = {x["expected"] for x in lines}
        if len(accounts) == 1:
            drafts.append(MemoryDraft(payee=key, direction=direction, account_code=accounts.pop(), how="imported"))
            continue
        payee_words = set(key.split())
        for account in sorted({x["expected"] for x in wrong}):
            mine = [memory.choice_words(x["description"]) - payee_words for x in lines if x["expected"] == account]
            others = [memory.choice_words(x["description"]) for x in lines if x["expected"] != account]
            words = set.intersection(*map(set, mine)) - set().union(*others)
            if words:
                picked = tuple(sorted(sorted(words), key=len, reverse=True)[:2])
                drafts.append(MemoryDraft(payee=key, words=tuple(sorted(picked)), direction=direction,
                                          account_code=account, how="imported"))
    return drafts


def learn(lines: list[dict], year_start: dt.date, settings: BusinessSettings, first_months: int = 3,
          slug: str = "") -> Report:
    """Learns from one company's scored lines (the dicts of its scored_lines.json) and scores the later months with
    and without the memories. year_start starts the company's year; settings are its own (memory.check refuses what a
    memory can't be)."""
    scored = [x for x in lines if x.get("expected") and x.get("verdict") not in SKIPPED]
    cut = _add_months(year_start, first_months)
    first = [x for x in scored if _date(x["date"]) < cut]
    later = [x for x in scored if _date(x["date"]) >= cut]
    transfers = [x for x in later if x["coded"] in settings.bank_accounts]
    later = [x for x in later if x["coded"] not in settings.bank_accounts]
    report = Report(slug=slug, lines_later=len(later), skipped_transfers=len(transfers))
    memories: list[Memory] = []
    for draft in _drafts(first):
        try:
            memory.check(draft, settings)
        except InvalidInput:
            report.refused += 1
            continue
        n = len(memories) + 1
        made_at = (dt.datetime(2000, 1, 1) + dt.timedelta(seconds=n)).isoformat()   # ordered, valid for any count
        memories.append(Memory(**draft.model_dump(), id=n, made_at=made_at))
    report.memories = len(memories)
    worse = []
    before = after = 0
    for x in later:
        found = memory.pick(memories, _transaction(x))
        final = found.account_code if found else x["coded"]
        before += x["coded"] == x["expected"]
        after += final == x["expected"]
        if final != x["coded"]:
            report.changed += 1
        if final == x["expected"] and x["coded"] != x["expected"]:
            report.fixed += 1
        if x["coded"] == x["expected"] and final != x["expected"]:
            report.worse += 1
            worse.append((found, x))
        if found is None and final != x["coded"]:
            report.changed_without_memory += 1
    if later:
        report.before, report.after = before / len(later), after / len(later)
    report.worse_lines = tuple(worse)
    return report


def settings_for(client: dict) -> BusinessSettings:
    """The company's settings from its client.json: its bank and card accounts (app_code) and business type; not the
    accounts' names, so a payee that is the client's own bank isn't refused (the module docstring)."""
    codes = tuple(b["app_code"] for b in client.get("bank_accounts", []))
    return BusinessSettings(business_name=client.get("name", ""), business_type=client.get("business_type"),
                            bank_accounts=codes or ("1200",), bank_account=(codes or ("1200",))[0])


def learn_folder(root: Path, first_months: int = 3) -> list[Report]:
    """One Report per company folder under root (those holding a scored_lines.json), in name order."""
    reports = []
    for folder in sorted(p for p in Path(root).iterdir() if (p / "scored_lines.json").exists()):
        client = json.loads((folder / "client.json").read_text())
        scored = json.loads((folder / "scored_lines.json").read_text())
        reports.append(learn(scored["lines"], dt.date.fromisoformat(client["year_start"]), settings_for(client),
                             first_months, slug=folder.name))
    return reports


def table(reports: list[Report]) -> str:
    """The reports as a markdown table, one row per company and a total row weighted by lines_later."""
    total = Report(slug="TOTAL")
    for r in reports:
        total.lines_later += r.lines_later
        total.before += r.before * r.lines_later
        total.after += r.after * r.lines_later
        for f in ("changed", "fixed", "worse", "changed_without_memory", "memories", "refused", "skipped_transfers"):
            setattr(total, f, getattr(total, f) + getattr(r, f))
    if total.lines_later:
        total.before /= total.lines_later
        total.after /= total.lines_later
    head = ("company", "lines_later", "before", "after", "changed", "fixed", "worse", "changed_without_memory",
            "memories", "refused", "skipped_transfers")
    rows = [head] + [(r.slug, r.lines_later, f"{r.before:.1%}", f"{r.after:.1%}", r.changed, r.fixed, r.worse,
                      r.changed_without_memory, r.memories, r.refused, r.skipped_transfers) for r in [*reports, total]]
    return "\n".join("| " + " | ".join(str(c) for c in row) + " |" for row in
                     [rows[0], ("---",) * len(head), *rows[1:]])


if __name__ == "__main__":
    out = learn_folder(Path(sys.argv[1]))
    print(table(out))
    for r in out:
        by_memory: dict = {}
        for found, x in r.worse_lines:
            by_memory.setdefault((found.id, found.payee, found.words, found.account_code), []).append(x)
        for (_, payee, words, account), xs in by_memory.items():
            print(f"worse: {r.slug}: memory {payee!r} {words} -> {account}: {len(xs)} lines, e.g. "
                  f"{xs[0]['description'][:60]!r} expected {xs[0]['expected']} coded {xs[0]['coded']}")
