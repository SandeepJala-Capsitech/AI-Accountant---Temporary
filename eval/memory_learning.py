"""The learning test for coding memories, on the accountants' workbooks (saved data only, no model calls).

For each company, the lines of its first months where the app coded differently from the accountant are taken as if
a person had corrected them with "Always" (a memory takes its line's direction, so a payee's receipts and payments
are learned apart): one payee memory to the accountant's account, or payee + words memories
when the payee's lines go to different accounts by wording. The later months are then scored with and without the
memories. Input: eval/private/workbooks/<slug>/{client.json, scored_lines.json}.

Simplifications: matching's own exclusions for till lines and a person's choices are ignored, so every later line a
memory matches takes its account. Later lines the app coded to one of the client's own bank accounts are transfers,
which the app's matching protects from memories: they are left out and counted as skipped_transfers.

    python -m eval.memory_learning eval/private/workbooks
"""
from __future__ import annotations

import datetime as dt
import json
import sys
from collections import Counter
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
    i = d.month - 1 + n
    return dt.date(d.year + i // 12, i % 12 + 1, 1)


def _amount(text) -> Decimal:
    return Decimal(str(text or "0").replace(",", "") or "0")


def _transaction(line: dict) -> Transaction:
    out = _amount(line.get("paid_out"))
    return Transaction(date=_date(line["date"]), description=line.get("description") or "",
                       counterparty=line.get("counterparty") or None,
                       direction="out" if out else "in", gross=out or _amount(line.get("paid_in")),
                       document_type="statement", account_code=line["coded"])


def _drafts(first: list[dict]) -> list[MemoryDraft]:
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
            account = Counter(x["expected"] for x in wrong).most_common(1)[0][0]
            drafts.append(MemoryDraft(payee=key, direction=direction, account_code=account, how="imported"))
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
        memories.append(Memory(**draft.model_dump(), id=n, made_at=f"2000-01-01T00:00:{n:02d}"))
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
    codes = tuple(b["app_code"] for b in client.get("bank_accounts", []))
    return BusinessSettings(business_name=client.get("name", ""), business_type=client.get("business_type"),
                            bank_accounts=codes or ("1200",), bank_account=(codes or ("1200",))[0])


def learn_folder(root: Path, first_months: int = 3) -> list[Report]:
    reports = []
    for folder in sorted(p for p in Path(root).iterdir() if (p / "scored_lines.json").exists()):
        client = json.loads((folder / "client.json").read_text())
        scored = json.loads((folder / "scored_lines.json").read_text())
        reports.append(learn(scored["lines"], dt.date.fromisoformat(client["year_start"]), settings_for(client),
                             first_months, slug=folder.name))
    return reports


def table(reports: list[Report]) -> str:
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
