"""The in-app memory test's harness (eval/memory_in_app.py), on a small workbook built here (no private data): the
person's answers to each kind of offer, and the scoring of the later months, knock-ons among them."""
import datetime as dt
from decimal import Decimal

from eval.memory_in_app import Report, draft_from, no_model, run, score
from ledgersync.models import Issue, RememberOffer, Transaction

CLIENT = {"name": "Test Co Ltd", "business_type": "limited_company", "year_start": "2025-04-01",
          "year_end": "2026-03-31", "vat_registered": False, "vat_from": None, "owners": [{"name": "Ann Smith"}],
          "related_companies": [], "nature_of_business": "",
          "bank_accounts": [{"key": "current", "name": "Current", "kind": "current", "app_code": "1200"},
                            {"key": "savings", "name": "Savings", "kind": "savings", "app_code": "1210"}]}


def line(date, payee, expected, coded, description=None, out="10.00", verdict=None, account="current"):
    return {"account": account, "date": date, "description": description or f"{payee} ref 1", "paid_out": out,
            "paid_in": "", "counterparty": payee, "expected": expected, "coded": coded,
            "verdict": verdict or ("same" if expected == coded else "different")}


LINES = [
    line("10/04/2025", "TROOLI", "7502", "7501"),                       # Always: TROOLI -> Telephone and Internet
    line("15/04/2025", "SHELL", "7300", "7300"),                        # right: not touched
    line("20/04/2025", "AMAZON", "7504", "7501", "AMAZON MKTPLACE"),    # Amazon sells everything: Just this once
    line("22/04/2025", None, "2330", "9998", "LONGCROFT LOAN 1301"),    # no payee: Always on the first word, kept
                                                                        # for the line's bank (Current)
    line("23/04/2025", None, "7400", "7400", "CASH WITHDRAWAL"),
    line("24/04/2025", "SAVINGS", "1210", "7501", "TO SAVINGS"),        # a bank: nothing offered
    line("25/04/2025", "TROOLI", "7500", "7501"),                       # the TROOLI memory says 7502: Just this line
    line("26/04/2025", "ACME", "2251", "7501"),                         # a second director's loan: refused
    line("27/04/2025", "ACME", "9998", "7501", verdict="accountant left in Suspense"),   # left out
    line("12/09/2025", "TROOLI", "7502", "7501"),                       # fixed by the memory
    line("15/09/2025", "SHELL", "7300", "7300"),
    line("20/09/2025", None, "2330", "9998", "LONGCROFT LOAN 1302"),    # fixed by the words memory
    line("21/09/2025", "AMAZON", "7504", "7501", "AMAZON MKTPLACE"),    # still wrong: no memory
]


def test_the_person_answers_each_kind_of_offer_as_the_page_would(mongo_store):
    with no_model():
        r = run(mongo_store, CLIENT, LINES, slug="test")
    assert r.lines_first == 8
    assert (r.memories, r.with_words, r.refused_offer, r.not_offered, r.just_this_line, r.refused_change) == \
        (1, 1, 1, 1, 1, 1)
    assert r.touched == 5 and r.active_memories == 2
    made = {(m["memory"], m["direction"], m["account"]) for m in r.made}
    assert made == {("TROOLI", "out", "7502"), ("lines mentioning loan on Current", "out", "2330")}


def test_the_later_months_are_scored_between_the_two_ledgers(mongo_store):
    with no_model():
        r = run(mongo_store, CLIENT, LINES, slug="test")
    assert r.lines_later == 4
    assert (r.before, r.after) == (0.25, 0.75)
    assert (r.changed, r.fixed, r.worse, r.remembered, r.knock_on, r.knock_on_first) == (2, 2, 0, 2, 0, 0)
    assert {x["description"] for x in r.changed_lines} == {"TROOLI ref 1", "LONGCROFT LOAN 1302"}


def _tx(account, remembered_by=None, issues=()):
    return Transaction(date=dt.date(2025, 9, 1), direction="out", gross=Decimal("10"), account_code=account,
                       document_type="statement", remembered_by=remembered_by,
                       issues=[Issue(code=c, message=c, severity="info") for c in issues])


def test_a_later_line_changed_with_no_memory_is_a_knock_on_with_its_issues():
    lines = [line("01/09/2025", "X", "7400", "1210"), line("02/09/2025", "Y", "7400", "7501")]
    before = {1: _tx("1210", issues=["transfer_paired"]), 2: _tx("7501")}
    after = {1: _tx("9998", issues=["transfer_unmatched"]), 2: _tx("7400", remembered_by=5)}
    r = Report()
    score("t", lines, [1, 2], before, after, {}, dt.date(2025, 7, 1), set(), {"1200", "1210"}, r)
    assert (r.changed, r.fixed, r.knock_on, r.remembered, r.like_later) == (2, 1, 1, 1, 1)
    knock = next(x for x in r.changed_lines if x["knock_on"])
    assert (knock["before"], knock["after"], knock["outcome"]) == ("1210", "9998", "still wrong")
    assert (knock["issues_appeared"], knock["issues_went"]) == (["transfer_unmatched"], ["transfer_paired"])


def test_always_makes_the_memory_the_page_s_draft_from_makes():
    offer = RememberOffer(payee="TROOLI LTD", account_code="7502", account_name="Telephone", direction="out",
                          bank_account="1200")
    draft = draft_from(offer, 7, "correction", ["roof"])
    assert (draft.payee, draft.words, draft.direction, draft.account_code, draft.how, draft.from_row,
            draft.made_by, draft.bank_account) == ("TROOLI LTD", ("roof",), "out", "7502", "correction", 7, "user",
                                                   None)
    # A rule on words alone is kept for the line's bank or card, as the page's draftFrom keeps it.
    words = draft_from(offer.model_copy(update={"payee": "", "bank_account": "1240"}), 7, "correction", ["interco"])
    assert (words.payee, words.words, words.bank_account) == ("", ("interco",), "1240")


def test_each_memory_made_records_the_lines_its_own_offer_would_recode(mongo_store):
    # Fix round 1: a memory on words recorded the refused offer's 0, not the narrowed offer it was made from.
    with no_model():
        r = run(mongo_store, CLIENT, LINES, slug="test")
    assert {m["memory"]: m["offer_lines"] for m in r.made} == {"TROOLI": 2, "lines mentioning loan on Current": 1}
