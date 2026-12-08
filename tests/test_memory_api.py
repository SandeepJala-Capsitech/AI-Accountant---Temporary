"""A client's coding memory through the API: the offer made after a person codes a line, making and forgetting a
memory, and the memory list."""
import datetime as dt

import pytest
from fakes import FakeModel
from fastapi.testclient import TestClient

from ledgersync import ledger_book
from ledgersync.config import Settings
from ledgersync.records import AgentRecords
from server import create_app

CUBE = {"name": "Business Cube Ltd", "business_type": "limited_company", "contact_name": "Jenny Clarke",
        "contact_email": "jenny@businesscube.co.uk", "first_year_end": "2027-03-31"}
YEAR = "2026-04-01"


@pytest.fixture
def api(mongo_store):
    opened = []

    def _make():
        app = create_app(Settings(warmup=False), model_client=FakeModel([]), store=mongo_store)
        client = TestClient(app, headers={"X-LedgerSync": "1"})   # as the LedgerSync pages send
        client.__enter__()
        opened.append(client)
        return client

    yield _make
    for client in opened:
        client.__exit__(None, None, None)


def add(client):
    resp = client.post("/api/clients", json=CUBE)
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


def manual(client, cid, *rows):
    resp = client.post(f"/api/clients/{cid}/uploads", json={"transactions": list(rows)})
    assert resp.status_code == 201, resp.text
    return {r["document_ref"]: r["id"] for r in resp.json()["transactions"]}


def line(ref, day, description, counterparty, gross="35.00", account_code="7501", direction="out"):
    """A bank line out of the current account."""
    return {"direction": direction, "gross": gross, "account_code": account_code, "date": f"2026-{day}",
            "description": description, "document_type": "statement", "counterparty": counterparty,
            "document_ref": ref}


def trooli(n):
    """3D Planning's broadband, read as postage."""
    return line(f"t{n}", f"0{n + 4}-02", f"TROOLI LTD / ref: TROOLI-900052{n}", "TROOLI LTD")


def ledger_rows(client, cid):
    return {r["document_ref"]: r for r in client.get(f"/api/clients/{cid}/years/{YEAR}/ledger").json()["transactions"]}


def offer(client, cid, row_id, account_code, *words):
    resp = client.get(f"/api/clients/{cid}/rows/{row_id}/remember",
                      params={"account_code": account_code, "words": list(words)})
    assert resp.status_code == 200, resp.text
    return resp.json()


def remember(client, cid, **draft):
    resp = client.post(f"/api/clients/{cid}/memories", json={"how": "correction", **draft})
    assert resp.status_code == 200, resp.text
    return resp.json()


def recode(client, cid, row_id, account_code):
    resp = client.patch(f"/api/clients/{cid}/rows/{row_id}", json={"account_code": account_code})
    assert resp.status_code == 200, resp.text


def test_the_offer_counts_the_lines_a_memory_would_recode(api):
    client = api()
    cid = add(client)
    ids = manual(client, cid, *[trooli(n) for n in range(5)])
    recode(client, cid, ids["t1"], "7504")   # a person's own choice: no memory changes it
    found = offer(client, cid, ids["t0"], "7502")
    assert (found["payee"], found["account_code"], found["account_name"]) == ("TROOLI LTD", "7502",
                                                                              "Telephone and Internet")
    assert (found["lines"], found["refused"], found["current"], found["overlaps"]) == (3, None, None, [])
    assert found["words_choices"] == []   # its lines read alike


def test_the_offer_for_an_out_row_has_its_direction_and_leaves_the_payees_in_lines(api):
    client = api()
    cid = add(client)
    refund = line("r0", "07-02", "TROOLI LTD refund", "TROOLI LTD", direction="in")
    ids = manual(client, cid, *[trooli(n) for n in range(3)], refund)
    found = offer(client, cid, ids["t0"], "7502")
    assert found["direction"] == "out"
    assert found["lines"] == 2   # the two other out lines, not the refund
    assert offer(client, cid, ids["r0"], "7502")["direction"] == "in"


def test_the_words_offered_are_those_that_tell_the_rows_own_direction_apart(api):
    client = api()
    cid = add(client)
    refund = line("r0", "07-02", "TROOLI LTD refund", "TROOLI LTD", direction="in")
    ids = manual(client, cid, *[line(f"b{n}", f"0{n + 4}-02", "TROOLI LTD broadband", "TROOLI LTD") for n in range(3)],
                 refund)
    assert offer(client, cid, ids["b0"], "7502")["words_choices"] == []   # its out lines all read alike


def test_the_offer_refuses_hmrc_without_words(api):
    client = api()
    cid = add(client)
    ids = manual(client, cid, line("h0", "05-02", "Sent money to HMRC VAT", "HMRC"))
    found = offer(client, cid, ids["h0"], "2320")
    assert "HMRC is paid for many different things" in found["refused"]


def test_the_offer_refuses_a_payee_rule_for_a_shop_that_sells_everything(api):
    client = api()
    cid = add(client)
    # Four lines, two of them Kindle: a shop is offered only words at most half its lines hold (in-app test G3).
    ids = manual(client, cid, line("k1", "05-02", "AMZN Mktp UK*KINDLE", "AMAZON", "7.99", "7504"),
                 line("k2", "06-02", "AMZN Mktp UK*KINDLE", "AMAZON", "4.99", "7504"),
                 line("ink", "07-02", "AMZN Mktp UK*PRINTER INK", "AMAZON", "21.00", "7504"),
                 line("paper", "08-02", "AMZN Mktp UK*PAPER", "AMAZON", "9.00", "7504"))
    found = offer(client, cid, ids["k1"], "6201")
    assert "Amazon sells everything" in found["refused"] and found["lines"] == 0
    assert found["words_choices"] == [["kindle"]]
    narrowed = offer(client, cid, ids["k1"], "6201", "Kindle ")
    assert (narrowed["refused"], narrowed["lines"]) == (None, 1)


def test_the_offer_for_a_line_with_no_payee_offers_only_words(api):
    client = api()
    cid = add(client)
    ids = manual(client, cid, line("a", "05-02", "LONGCROFT1301 TFR", "", "500.00", "7504"),
                 line("b", "06-02", "LONGCROFT1302 TFR", "", "600.00", "7504"),
                 line("c", "07-02", "CARD PAYMENT TO SHELL", "", "60.00", "7400"))
    found = offer(client, cid, ids["a"], "2330")
    assert (found["payee"], found["lines"]) == ("", 0)
    assert found["refused"] == "This line names no payee, so only words can be remembered."
    words = offer(client, cid, ids["a"], "2330", "longcroft")
    assert words["lines"] == 1


def test_the_offer_offers_the_words_that_tell_a_payees_lines_apart(api):
    client = api()
    cid = add(client)
    ids = manual(client, cid, line("roof1", "05-05", "D SMALLMAN , FLAT 3 ROOF , FP", "D SMALLMAN", "900.00", "5000"),
                 line("roof2", "06-05", "D SMALLMAN , FLAT 4 ROOF , FP", "D SMALLMAN", "700.00", "5000"),
                 line("flat1", "07-06", "D SMALLMAN , FLAT 3 , FP", "D SMALLMAN", "800.00", "5000"),
                 line("flat2", "08-06", "D SMALLMAN , FLAT 4 , FP", "D SMALLMAN", "850.00", "5000"))
    assert offer(client, cid, ids["roof1"], "7800")["words_choices"] == [["roof"]]
    assert offer(client, cid, ids["flat1"], "7800")["words_choices"] == []   # no word of its own tells it apart
    narrowed = offer(client, cid, ids["roof1"], "7800", "roof")
    assert narrowed["lines"] == 1


def test_making_and_forgetting_a_memory_changes_the_books_and_the_log(api, mongo_store):
    client = api()
    cid = add(client)
    ids = manual(client, cid, *[trooli(n) for n in range(5)])
    made = remember(client, cid, payee="TROOLI LTD", account_code="7502", from_row=ids["t0"], made_by="Jenny")
    assert (made["payee"], made["account_code"], made["made_by"], made["forgotten_at"]) == ("trooli", "7502", "user",
                                                                                            None)
    rows = ledger_rows(client, cid)
    assert {(r["account_code"], r["remembered_by"]) for r in rows.values()} == {("7502", made["id"])}
    [view] = client.get(f"/api/clients/{cid}/years/{YEAR}/memories").json()
    assert (view["id"], view["lines"], view["account_name"], view["description"], view["overlaps"],
            view["overridden"]) == (made["id"], 5, "Telephone and Internet", "TROOLI", [], 0)
    records = AgentRecords(mongo_store.db)
    [change] = [c for c in records.changes(cid) if c.kind == "memory_made"]
    assert (change.summary, change.actor, change.row_ids, change.year_start) == (
        "Remembered: TROOLI → Telephone and Internet", "user", [ids["t0"]], None)
    # settled in the background as the change was logged: the posting already books the lines as remembered
    assert ledger_book.unposted_changes(mongo_store, records, cid, dt.date(2026, 4, 1)) == 0

    forgot = client.delete(f"/api/clients/{cid}/memories/{made['id']}")
    assert forgot.status_code == 200 and forgot.json()["forgotten_at"]
    rows = ledger_rows(client, cid)
    assert {(r["account_code"], r["remembered_by"]) for r in rows.values()} == {("7501", None)}
    [change] = [c for c in records.changes(cid) if c.kind == "memory_forgotten"]
    assert change.summary == "Forgot: TROOLI → Telephone and Internet"
    assert ledger_book.unposted_changes(mongo_store, records, cid, dt.date(2026, 4, 1)) == 0
    assert [c.kind for c in records.changes(cid)][-2:] == ["memory_made", "memory_forgotten"]
    [view] = client.get(f"/api/clients/{cid}/years/{YEAR}/memories").json()
    assert (view["forgotten_at"] is not None, view["lines"]) == (True, 0)
    again = client.delete(f"/api/clients/{cid}/memories/{made['id']}")
    assert (again.status_code, again.json()["detail"]["code"]) == (404, "not_found")


def test_a_memory_for_the_clients_own_bank_is_refused(api):
    client = api()
    cid = add(client)
    refused = client.post(f"/api/clients/{cid}/memories",
                          json={"payee": "TROOLI LTD", "account_code": "1200", "how": "correction"})
    assert (refused.status_code, refused.json()["detail"]["code"]) == (422, "invalid_input")
    unsent = client.post(f"/api/clients/{cid}/memories", headers={"X-LedgerSync": ""},
                         json={"payee": "TROOLI LTD", "account_code": "7502", "how": "correction"})
    assert unsent.status_code == 403
    assert client.get(f"/api/clients/{cid}").json()["memories"] == []


def test_a_memorys_words_are_kept_lowercase_and_trimmed(api):
    client = api()
    cid = add(client)
    made = remember(client, cid, words=[" Longcroft ", ""], account_code="2330")
    assert (made["payee"], made["words"]) == ("", ["longcroft"])


def test_the_offer_for_a_remembered_row_names_its_memory(api):
    client = api()
    cid = add(client)
    ids = manual(client, cid, *[trooli(n) for n in range(3)])
    made = remember(client, cid, payee="TROOLI LTD", account_code="7502", from_row=ids["t0"])
    found = offer(client, cid, ids["t1"], "7504")
    assert (found["current"]["id"], found["current"]["lines"]) == (made["id"], 3)
    assert ([o["id"] for o in found["overlaps"]], found["lines"]) == ([made["id"]], 2)   # t0 and t2
    recode(client, cid, ids["t1"], "7504")   # the person codes it otherwise: Update the memory, or Just this line
    assert offer(client, cid, ids["t1"], "7504")["current"]["id"] == made["id"]


def test_a_memory_people_keep_overriding_says_so(api):
    client = api()
    cid = add(client)
    ids = manual(client, cid, *[trooli(n) for n in range(5)])
    made = remember(client, cid, payee="TROOLI LTD", account_code="7502")
    recode(client, cid, ids["t1"], "7504")
    recode(client, cid, ids["t2"], "7504")
    [view] = client.get(f"/api/clients/{cid}/years/{YEAR}/memories").json()
    assert (view["id"], view["lines"], view["overridden"]) == (made["id"], 3, 2)


def test_a_memory_that_recodes_another_memorys_lines_says_so(api):
    client = api()
    cid = add(client)
    ids = manual(client, cid, line("site1", "05-03", "TRAVIS PERKINS LONGCROFT", "TRAVIS PERKINS", "240.00"),
                 line("site2", "06-03", "TRAVIS PERKINS LONGCROFT", "TRAVIS PERKINS", "120.00"),
                 line("shop", "07-03", "TRAVIS PERKINS", "TRAVIS PERKINS", "60.00"))
    repairs = remember(client, cid, payee="TRAVIS PERKINS", account_code="7800")
    found = offer(client, cid, ids["site1"], "2330", "longcroft")
    assert found["lines"] == 1
    assert [(o["id"], o["lines"]) for o in found["overlaps"]] == [(repairs["id"], 3)]
    loans = remember(client, cid, payee="TRAVIS PERKINS", words=["longcroft"], account_code="2330")
    views = {v["id"]: v for v in client.get(f"/api/clients/{cid}/years/{YEAR}/memories").json()}
    assert [list(views)[0], views[loans["id"]]["overlaps"], views[repairs["id"]]["overlaps"]] == [
        loans["id"], [repairs["id"]], []]
    assert (views[loans["id"]]["lines"], views[repairs["id"]]["lines"]) == (2, 1)
    assert views[loans["id"]]["description"] == "TRAVIS PERKINS mentioning longcroft"


def test_an_unknown_row_client_or_year_is_not_found(api):
    client = api()
    cid = add(client)
    assert client.get(f"/api/clients/{cid}/rows/99/remember", params={"account_code": "7502"}).status_code == 404
    assert client.get(f"/api/clients/{cid}/years/2020-04-01/memories").status_code == 404
    assert client.delete(f"/api/clients/{cid}/memories/99").status_code == 404
    assert client.post("/api/clients/999/memories",
                       json={"payee": "TROOLI", "account_code": "7502", "how": "correction"}).status_code == 404


def preview(client, cid, **draft):
    words = draft.pop("words", [])
    return client.get(f"/api/clients/{cid}/memories/preview", params={**draft, "words": words})


def test_a_memory_made_by_hand_says_what_it_would_do_before_it_is_kept(api):
    # Final review I3: the list's form saved a memory at once, with no word of the lines it recodes (spec section 2:
    # a new memory says so when it is made). The preview says it, and keeps nothing.
    client = api()
    cid = add(client)
    manual(client, cid, *[trooli(n) for n in range(3)], line("s0", "07-02", "SHELL SEVENOAKS", "Shell"))
    kept = remember(client, cid, payee="TROOLI LTD", account_code="7502", how="by_hand")
    found = preview(client, cid, words=["trooli"], account_code="7504")
    assert found.status_code == 200, found.text
    body = found.json()
    assert (body["lines"], body["description"], body["account_name"]) == (3, "lines mentioning trooli",
                                                                           "Office Stationery")
    assert [o["id"] for o in body["overlaps"]] == [kept["id"]]   # it takes the lines the TROOLI memory codes
    # Changing the TROOLI memory itself: its lines move, and the memory it replaces isn't one it takes them from.
    changed = preview(client, cid, payee="TROOLI", account_code="7504", replaces=kept["id"]).json()
    assert (changed["lines"], changed["overlaps"]) == (3, [])
    assert preview(client, cid, payee="TROOLI", account_code="7502").json()["lines"] == 0   # already there
    refused = preview(client, cid, words=["a"], account_code="7504")
    assert (refused.status_code, refused.json()["detail"]["code"]) == (422, "invalid_input")
    assert [m["id"] for m in client.get(f"/api/clients/{cid}/years/{YEAR}/memories").json()] == [kept["id"]]


def test_a_line_with_no_payee_is_offered_only_words_a_rule_on_words_alone_can_rest_on(api):
    # Final review I3: a rule on words alone needs a word of 4 or more letters, so a shorter one isn't offered.
    client = api()
    cid = add(client)
    ids = manual(client, cid, line("a", "05-02", "LONGCROFT VAN HIRE", "", "500.00", "7504"),
                 line("b", "06-02", "LONGCROFT VAN", "", "600.00", "7504"),
                 line("c", "07-02", "CARD PAYMENT TO SHELL", "", "60.00", "7400"))
    assert offer(client, cid, ids["a"], "2330")["words_choices"] == [["longcroft"], ["hire"]]


def test_the_offer_refuses_a_payee_rule_for_a_name_on_many_kinds_of_line(api):
    # In-app test G1: Green Courier's reader named 391 lines "Bank"; Always on one VAT charge recoded 348 of them.
    client = api()
    cid = add(client)
    ids = manual(client, cid, line("v", "05-02", "V.A.T. Charge (S)", "Bank", "12.00", "7901"),
                 line("d1", "06-02", "Discounting Charge", "Bank", "40.00", "7901"),
                 line("d2", "07-02", "Discounting Charge", "Bank", "41.00", "7901"))
    found = offer(client, cid, ids["v"], "7603")
    assert found["refused"] == ("Bank is a name on many different kinds of line, so a memory for it needs words that "
                                "tell this kind apart.")
    assert found["lines"] == 0


def test_a_memory_to_an_account_the_rows_edit_refuses_is_refused(api):
    # In-app test G6: a memory to 2301 (the part of a loan due after a year) was kept, though no row can be coded there.
    client = api()
    cid = add(client)
    ids = manual(client, cid, line("b1", "05-02", "BBLS LOAN", "BBLS", "500.00", "2300"))
    edit = client.patch(f"/api/clients/{cid}/rows/{ids['b1']}", json={"account_code": "2301"})
    assert edit.status_code == 422
    refused = client.post(f"/api/clients/{cid}/memories",
                          json={"payee": "BBLS", "account_code": "2301", "how": "by_hand"})
    assert (refused.status_code, refused.json()["detail"]["message"]) == (
        422, "Loans Due After One Year can't be chosen on a bank line, so a memory can't code lines to it.")
    assert client.get(f"/api/clients/{cid}").json()["memories"] == []


# ─── G3 (in-app test, 8 Dec 2026): the first word offered undid the "sells everything" refusal ───────────────────

def test_web_and_card_noise_is_never_offered_as_words(api):
    # Avanti's and Green Courier's Amazon: "www" and "gbr" are in nearly every line, so "AMAZON mentioning www" was in
    # effect a memory for all of Amazon.
    client = api()
    cid = add(client)
    ids = manual(client, cid, line("a1", "05-02", "WWW.AMAZON.CO.UK GBR", "AMAZON", "12.00", "7504"),
                 line("a2", "06-02", "WWW.AMAZON.CO.UK", "AMAZON", "8.00", "7504"),
                 line("a3", "07-02", "AMAZON.CO.UK GBR", "AMAZON", "9.00", "7504"),
                 line("a4", "08-02", "AMAZON.CO.UK", "AMAZON", "7.00", "7504"))
    found = offer(client, cid, ids["a1"], "6201")
    assert "Amazon sells everything" in found["refused"]
    assert found["words_choices"] == []   # neither "www" nor "gbr": nothing can be remembered, Just this once


def test_a_shop_is_offered_only_words_few_of_its_lines_hold(api):
    # Avanti: "AMAZON ... Kindle" offers "kindle"; a word most of the shop's lines hold ("digital") narrows nothing.
    client = api()
    cid = add(client)
    ids = manual(client, cid, line("k", "05-02", "AMAZON DIGITAL KINDLE", "AMAZON", "4.99", "7504"),
                 line("d1", "06-02", "AMAZON DIGITAL MUSIC", "AMAZON", "0.99", "7504"),
                 line("d2", "07-02", "AMAZON DIGITAL VIDEO", "AMAZON", "2.99", "7504"),
                 line("p1", "08-02", "AMAZON PRINTER PAPER", "AMAZON", "21.00", "7504"),
                 line("p2", "09-02", "AMAZON PRINTER INK", "AMAZON", "30.00", "7504"))
    assert offer(client, cid, ids["k"], "8201")["words_choices"] == [["kindle"]]
    # A payee that isn't too wide is offered the words most of its lines hold, as before.
    ids = manual(client, cid, *[line(f"t{n}", f"0{n + 5}-03", f"TROOLI {'BROADBAND' if n < 3 else 'ROUTER'}", "TROOLI",
                                     "30.00", "7501") for n in range(4)])
    assert offer(client, cid, ids["t0"], "7502")["words_choices"] == [["broadband"]]


def test_a_name_on_many_kinds_of_line_is_offered_the_words_that_tell_its_kinds_apart(api):
    # Controller's ruling on the fix report: the half rule is for shops only. For "Bank" the word that tells a kind
    # apart is often one most of its lines hold: "discounting" is on 301 of Green Courier's 391 "Bank" lines.
    client = api()
    cid = add(client)
    ids = manual(client, cid, line("v", "05-02", "V.A.T. Charge (S)", "Bank", "2.40", "7901"),
                 line("v2", "05-09", "V.A.T. Charge (S)", "Bank", "2.10", "7901"),
                 *[line(f"d{n}", f"{n + 6:02d}-02", "Discounting Charge", "Bank", "40.00", "7901") for n in range(5)])
    found = offer(client, cid, ids["d0"], "7903")
    assert "Bank is a name on many different kinds of line" in found["refused"]
    assert found["words_choices"] == [["discounting"]]   # 5 of its 7 lines; not "charge", which all of them hold
    narrowed = offer(client, cid, ids["d0"], "7903", "discounting")
    assert (narrowed["refused"], narrowed["lines"]) == (None, 4)


def test_of_two_words_that_split_a_payees_lines_alike_the_narrower_comes_first(api):
    # In-app test (8 Dec 2026): a person moved Green Courier's "V.A.T. Charge (S)" off Bank Charges; every "Bank"
    # line with "charge" was on Bank Charges too, as the accountant kept them, and "charge" came first because more
    # lines hold it. A memory on the narrower word errs to asking.
    client = api()
    cid = add(client)
    ids = manual(client, cid, line("s", "05-02", "Service Charge", "Bank", "8.00", "7901"),
                 line("s2", "05-09", "Service Charge", "Bank", "8.00", "7901"),
                 *[line(f"d{n}", f"{n + 6:02d}-02", "Discounting Charge", "Bank", "40.00", "7901") for n in range(5)],
                 line("i", "05-20", "Interest", "Bank", "3.00", "7900"))
    assert offer(client, cid, ids["s"], "7603")["words_choices"] == [["service"], ["charge"]]


def test_a_bank_line_written_v_a_t_is_offered_the_word_vat(api):
    client = api()
    cid = add(client)
    ids = manual(client, cid, line("v", "05-02", "V.A.T. Charge (S)", "Bank", "100.00", "7901"),
                 line("v2", "05-09", "V.A.T. Charge (S)", "Bank", "100.00", "7901"),
                 *[line(f"d{n}", f"{n + 6:02d}-02", "Discounting Charge", "Bank", "40.00", "7901") for n in range(5)],
                 line("i", "05-20", "Interest", "Bank", "3.00", "7900"))
    found = offer(client, cid, ids["v"], "7603")
    assert found["words_choices"] == [["vat"], ["charge"]]
    narrowed = offer(client, cid, ids["v"], "7603", "vat")
    assert (narrowed["refused"], narrowed["lines"]) == (None, 1)   # the other "V.A.T. Charge", not the charges
    assert narrowed["from_accounts"] == [{"code": "7901", "name": "Bank Charges", "lines": 1}]


def test_hmrc_is_offered_the_word_that_names_the_tax_however_many_of_its_lines_hold_it(api):
    client = api()
    cid = add(client)
    ids = manual(client, cid, *[line(f"p{n}", f"0{n + 5}-19", f"HMRC PAYE 120PA00{n}", "HMRC", "900.00", "9998")
                                for n in range(3)], line("v", "08-07", "HMRC VAT 4417", "HMRC", "2000.00", "9998"))
    assert offer(client, cid, ids["p0"], "2210")["words_choices"][0] == ["paye"]   # 3 of HMRC's 4 lines


# ─── G2 (in-app test, 8 Dec 2026): the offer said how many lines, not where they come from ───────────────────────

def revolut(ref, day, description, account_code):
    return line(ref, day, description, "Revolut", "10.00", account_code)


def test_the_offer_says_which_accounts_its_lines_are_on_now_and_ranks_the_words_that_split_them(api):
    # 2102 Commodities: Always for Revolut's money out (crypto conversions, to the director's loan) also took its plan
    # fees off Bank Charges, which the app had right. The offer said only "and 15 other lines", and its first word,
    # "gbp", was in the fees too; "rate", which the fees lack, came third.
    client = api()
    cid = add(client)
    ids = manual(client, cid, revolut("fx1", "05-01", "Main GBP -> USDT FX Rate GBP 1 USDT 1.32", "9998"),
                 revolut("fx2", "06-01", "Main GBP -> USDT FX Rate GBP 1 USDT 1.30", "9998"),
                 revolut("fee1", "05-24", "Main GBP Revolut Business Fee Basic plan fee", "7901"),
                 revolut("fee2", "09-24", "Revolut Business Fee Basic plan fee", "7901"))
    recode(client, cid, ids["fx1"], "2250")
    found = offer(client, cid, ids["fx1"], "2250")
    assert found["lines"] == 3
    assert found["from_accounts"] == [{"code": "7901", "name": "Bank Charges", "lines": 2},
                                      {"code": "9998", "name": "Suspense", "lines": 1}]
    # Words the other Suspense line holds and the fees don't come first; then those more lines hold.
    assert found["words_choices"] == [["rate"], ["usdt"], ["gbp"]]
    narrowed = offer(client, cid, ids["fx1"], "2250", "rate")
    assert (narrowed["lines"], narrowed["from_accounts"]) == (1, [{"code": "9998", "name": "Suspense", "lines": 1}])


def test_an_offer_that_recodes_no_other_line_comes_from_no_account(api):
    client = api()
    cid = add(client)
    ids = manual(client, cid, trooli(0))
    assert offer(client, cid, ids["t0"], "7502")["from_accounts"] == []


# ─── G4 (in-app test, 8 Dec 2026): a words-only memory made from a line reached the other accounts' lines ─────────

CARD_CO = {**CUBE, "name": "Card Co Ltd", "bank_accounts": [
    {"name": "Current Account", "kind": "current", "code": "1200"},
    {"name": "Company Credit Card", "kind": "credit_card", "code": "1240"}]}


def upload(client, cid, bank, *rows):
    """Lines added by hand to one of the client's banks or cards."""
    resp = client.post(f"/api/clients/{cid}/uploads", json={"transactions": [{**r, "bank_account": bank} for r in rows]})
    assert resp.status_code == 201, resp.text
    return {r["document_ref"]: r["id"] for r in resp.json()["transactions"]}


def test_a_memory_on_words_alone_made_from_a_line_codes_only_that_banks_lines(api):
    # 3D Planning's Amex: "lines mentioning received" made from the card's "PAYMENT RECEIVED - THANK YOU" would have
    # moved a customer's FASTER PAYMENT RECEIVED on the current account from Sales to Inter-company Loans.
    client = api()
    resp = client.post("/api/clients", json=CARD_CO)
    assert resp.status_code == 201, resp.text
    cid = resp.json()["id"]
    card = upload(client, cid, "1240",
                  line("thanks", "04-10", "PAYMENT RECEIVED - THANK YOU", "", "500.00", "9998", "in"),
                  line("thanks2", "05-10", "PAYMENT RECEIVED - THANK YOU", "", "450.00", "9998", "in"))
    current = upload(client, cid, "1200",
                     line("inv", "05-02", "FASTER PAYMENT RECEIVED REF INV 1043", "", "1200.00", "4000", "in"))
    recode(client, cid, card["thanks"], "2330")
    found = offer(client, cid, card["thanks"], "2330", "received")
    assert (found["bank_account"], found["bank_name"]) == ("1240", "Company Credit Card")
    assert (found["lines"], found["from_accounts"]) == (1, [{"code": "9998", "name": "Suspense", "lines": 1}])
    made = remember(client, cid, payee="", words=["received"], direction="in", account_code="2330",
                    from_row=card["thanks"], bank_account="1240")
    assert made["bank_account"] == "1240"
    rows = ledger_rows(client, cid)
    assert (rows["thanks2"]["account_code"], rows["thanks2"]["remembered_by"]) == ("2330", made["id"])
    assert (rows["inv"]["account_code"], rows["inv"]["remembered_by"]) == ("4000", None)
    [view] = client.get(f"/api/clients/{cid}/years/{YEAR}/memories").json()
    assert view["description"] == "lines mentioning received on Company Credit Card"
    assert offer(client, cid, current["inv"], "4000")["bank_account"] == "1200"


def test_a_memory_made_by_hand_can_be_kept_for_one_bank(api):
    client = api()
    resp = client.post("/api/clients", json=CARD_CO)
    cid = resp.json()["id"]
    upload(client, cid, "1240", line("c", "05-02", "LONGCROFT VAN HIRE", "", "60.00", "7504"))
    upload(client, cid, "1200", line("b", "05-03", "LONGCROFT RENT", "", "900.00", "7504"))
    both = preview(client, cid, words=["longcroft"], account_code="2330").json()
    card = preview(client, cid, words=["longcroft"], account_code="2330", bank_account="1240").json()
    assert (both["lines"], card["lines"]) == (2, 1)
    assert card["description"] == "lines mentioning longcroft on Company Credit Card"


# ─── G5 (in-app test, 8 Dec 2026): "Just this line" never said how often a memory is overridden ──────────────────

def test_the_offer_says_how_often_people_coded_the_memorys_lines_otherwise(api):
    client = api()
    cid = add(client)
    ids = manual(client, cid, *[trooli(n) for n in range(5)])
    made = remember(client, cid, payee="TROOLI LTD", account_code="7502")
    recode(client, cid, ids["t1"], "7504")
    assert offer(client, cid, ids["t1"], "7504")["current"]["overridden"] == 1
    recode(client, cid, ids["t2"], "7600")
    found = offer(client, cid, ids["t2"], "7600")
    assert (found["current"]["id"], found["current"]["overridden"], found["current"]["lines"]) == (made["id"], 2, 3)



# ─── Fix round 1 (review of 8 Dec 2026) ──────────────────────────────────────────────────────────────────────────

def test_a_line_with_no_payee_is_offered_the_words_that_tell_its_own_banks_lines_apart(api):
    # The memory offered for a line with no payee is kept for the line's bank (G4), so its word choices count that
    # bank's lines only: "longcroft" is on every card line, so it tells none of them apart, whatever the current
    # account's lines hold.
    client = api()
    resp = client.post("/api/clients", json=CARD_CO)
    cid = resp.json()["id"]
    card = upload(client, cid, "1240", line("hire", "05-02", "LONGCROFT VAN HIRE", "", "60.00", "7504"),
                  line("van", "05-09", "LONGCROFT VAN", "", "50.00", "7504"))
    upload(client, cid, "1200", *[line(f"d{n}", f"0{n + 6}-02", "VAN HIRE DEPOT", "", "80.00", "7700")
                                  for n in range(3)])
    assert offer(client, cid, card["hire"], "2330")["words_choices"] == [["hire"]]
