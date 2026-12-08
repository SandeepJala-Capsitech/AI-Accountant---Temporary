"""A coding memory: what it matches, which one wins, and what can't be remembered."""
import datetime as dt

import pytest

from ledgersync import memory
from ledgersync.errors import InvalidInput
from ledgersync.memory import payee_key
from ledgersync.models import BusinessSettings, Direction, Memory, MemoryDraft

from tests.helpers import row


def mem(id=1, payee="", words=(), account="7502", made_at="2026-01-01T00:00:00", direction=None) -> Memory:
    return Memory(id=id, payee=payee_key(payee), words=words, direction=direction, account_code=account,
                  made_by="a@firm.test", made_at=made_at, how="correction")


def line(description="x", counterparty=None, direction="out"):
    return row(description=description, counterparty=counterparty, direction=direction, gross="10.00")


def test_a_payee_memory_matches_the_payee_however_it_is_written():
    m = mem(payee="TROOLI LTD")
    assert memory.matches(m, line(counterparty="Trooli Ltd"))
    assert memory.matches(m, line(counterparty="TROOLI LIMITED"))
    assert memory.matches(m, line(description="TROOLI LTD / ref: TROOLI-9000528"))
    assert not memory.matches(m, line(counterparty="TROOLIX"))


def test_words_narrow_a_payee_memory():
    m = mem(payee="d smallman", words=("roof",))
    assert memory.matches(m, line("D SMALLMAN , FLAT 3 ROOF , FP 09/10/24"))
    assert not memory.matches(m, line("D SMALLMAN , FLAT 3 , FP 12/02/25"))


def test_a_keyword_memory_matches_any_payee():
    m = mem(words=("longcroft",))
    assert memory.matches(m, line("T2 TILING / ref: Longcroft1301"))
    assert memory.matches(m, line("Amelia Viner / ref: LongcroftAppliance"))
    assert memory.matches(m, line("Site Response Services Ltd / ref: Inv460-Longcroft"))
    assert not memory.matches(m, line("LONGCOURT LTD"))


def test_a_word_matches_the_start_of_a_word_in_the_line():
    m = mem(payee="m meloni", words=("pay",))
    assert memory.matches(m, line("M MELONI 100000001575508662 PAYJUNE"))
    assert memory.matches(m, line("M MELONI 300000001554721588 PAY"))
    assert not memory.matches(m, line("M MELONI 500000001689935525 EXP."))


def test_the_most_specific_memory_wins_then_the_newest():
    tx = line("TRAVIS PERKINS LONGCROFT")
    assert memory.pick([mem(1, payee="TRAVIS PERKINS", account="7800"),
                        mem(2, words=("longcroft",), account="2330")], tx).account_code == "2330"
    older, newer = mem(1, payee="TROOLI", made_at="2026-01-01"), mem(2, payee="TROOLI", made_at="2026-02-01")
    assert memory.pick([newer, older], line("TROOLI")).id == 2
    assert memory.pick([older, newer], line("TROOLI")).id == 2
    assert memory.pick([older], line("SOMEONE ELSE")) is None


def test_direction_must_fit():
    m = mem(payee="TROOLI", direction=Direction.OUT)
    assert memory.matches(m, line("TROOLI", direction="out"))
    assert not memory.matches(m, line("TROOLI", direction="in"))


def test_the_words_a_person_can_pick():
    assert memory.line_tokens("T2 TILING / ref: Longcroft1301") == ("t2", "tiling", "ref", "longcroft1301")
    assert memory.choice_words("T2 TILING / ref: Longcroft1301") == {"tiling", "ref"}


def test_a_short_form_written_with_dots_is_one_word():
    # In-app test (8 Dec 2026): Green Courier's "V.A.T. Charge (S)" read as "v", "a", "t" and "charge", so the only
    # word the app could offer to narrow a "Bank" memory was "charge", on 324 of its Bank Charges lines.
    assert memory.choice_words("V.A.T. Charge (S)") == {"vat", "charge"}
    assert memory.choice_words("P.A.Y.E 120PA00 / www.hmrc.gov.uk") == {"paye", "www", "hmrc", "gov"}
    vat = mem(words=("vat",), account="7603")
    assert memory.matches(vat, line("V.A.T. Charge (S)", "Bank"))
    assert memory.Index([vat]).pick(line("V.A.T. Charge (S)", "Bank")).id == vat.id
    assert not memory.matches(vat, line("Discounting Charge", "Bank"))
    # A payee written with initials still matches a line with no payee that writes them with dots.
    smith = mem(payee="A J SMITH")
    assert memory.matches(smith, line("A.J. SMITH ROOFING"))
    assert memory.Index([smith]).pick(line("A.J. SMITH ROOFING")).id == smith.id


SETTINGS = BusinessSettings(business_type="limited_company", bank_accounts=("1200",))
SOLE_TRADER = BusinessSettings(business_type="sole_trader")


def draft(payee="TROOLI", words=(), account="7502") -> MemoryDraft:
    return MemoryDraft(payee=payee, words=words, account_code=account, made_by="a@firm.test", how="correction")


@pytest.mark.parametrize("bad, settings", [
    (draft(account="9998"), SETTINGS),
    (draft(account="1200"), SETTINGS),
    (draft(account="1240"), SETTINGS),
    (draft(payee=""), SETTINGS),
    (draft(payee="AMAZON UK"), SETTINGS),
    (draft(account="0000"), SETTINGS),
    (draft(account="2250"), SOLE_TRADER),
])
def test_what_cant_be_remembered(bad, settings):
    with pytest.raises(InvalidInput):
        memory.check(bad, settings)


def test_what_can_be_remembered():
    memory.check(draft(payee="AMAZON UK", words=("kindle",)), SETTINGS)
    memory.check(draft(payee="", words=("longcroft",), account="2330"), SETTINGS)


def test_a_line_says_which_memory_coded_it_and_that_is_never_saved():
    from ledgersync import rows
    assert row(gross="10.00").remembered_by is None
    assert "remembered_by" not in rows.INPUTS


@pytest.mark.parametrize("words", [("",), ("  ",), ("Kindle",), ("kin dle",), ("kindle!",)])
def test_a_memorys_words_must_be_plain_lowercase_words(words):
    with pytest.raises(InvalidInput):
        memory.check(draft(payee="", words=words), SETTINGS)
    with pytest.raises(InvalidInput):
        memory.check(draft(payee="AMAZON UK", words=words), SETTINGS)


def test_a_payee_memory_needs_the_whole_payee_name_when_the_line_has_one():
    assert not memory.matches(mem(payee="angel"), line(description="704 DEBORAH ANGEL", counterparty="Deborah Angel"))
    assert not memory.matches(mem(payee="tide"), line(description="ZOOM.US 888 Tide Card: ****1234", counterparty="Zoom"))
    assert not memory.matches(mem(payee="p j"), line(description="MR J P ROWE", counterparty="J P Rowe"))
    assert memory.matches(mem(payee="trooli"), line(counterparty="TROOLI LIMITED"))


def test_a_line_with_no_payee_matches_on_a_contiguous_run_of_whole_words():
    assert memory.matches(mem(payee="trooli"), line(description="TROOLI LTD / ref: TROOLI-9000528"))
    assert memory.matches(mem(payee="d smallman"), line(description="D SMALLMAN , FLAT 3 ROOF"))
    assert not memory.matches(mem(payee="d smallman"), line(description="MRS A D SMALL MAN"))
    assert not memory.matches(mem(payee="smallman d"), line(description="D SMALLMAN , FLAT 3 ROOF"))


def test_a_payee_is_the_same_however_its_name_is_spaced():
    assert memory.matches(mem(payee="Buy A Plan"), line(counterparty="BUYAPLAN"))
    assert memory.matches(mem(payee="mcdonalds"), line(counterparty="MCDONALD S"))
    assert memory.matches(mem(payee="mcdonald s"), line(description="MCDONALDS SEVENOAKS GOODS"))
    assert memory.matches(mem(payee="buyaplan"), line(description="BUY A PLAN LONDON"))
    assert not memory.matches(mem(payee="buy"), line(counterparty="BUYAPLAN"))      # still the whole name
    assert not memory.matches(mem(payee="mcdonald"), line(description="MCDONALDS SEVENOAKS"))


def test_hmrc_is_paid_for_many_things_so_its_memory_needs_words():
    # A company's settings: Corporation Tax (2320) is a company's account, which a row of a business of no known kind
    # can't be coded to (G6: a memory refuses what the row's Edit refuses).
    with pytest.raises(InvalidInput, match="HMRC is paid for many different things"):
        memory.check(MemoryDraft(payee="HMRC", account_code="2320", how="correction"), SETTINGS)
    with pytest.raises(InvalidInput, match="HMRC"):
        memory.check(MemoryDraft(payee="HMRC Shipley", account_code="2320", how="correction"), SETTINGS)
    memory.check(MemoryDraft(payee="HMRC", words=("shipley",), account_code="2320", how="correction"), SETTINGS)


def test_amazon_marketplace_spellings_are_amazon():
    for spelling in ("AMZNMKTPLACE", "AMZN Mktp UK", "Amazon.co.uk*AB12", "AMZNMktplace"):
        with pytest.raises(InvalidInput, match="Amazon"):
            memory.check(MemoryDraft(payee=spelling, account_code="7500", how="correction"), BusinessSettings())


def test_of_two_memories_as_narrow_made_in_the_same_second_the_one_made_last_wins():
    # Final review M4: times are kept to the second, so two memories made in one second tied, and the first listed won.
    first = mem(1, payee="TROOLI", account="7502", made_at="2026-01-01T09:00:00+00:00")
    second = mem(2, payee="TROOLI", account="7504", made_at="2026-01-01T09:00:00+00:00")
    assert memory.pick([first, second], line("TROOLI")).id == 2
    assert memory.pick([second, first], line("TROOLI")).id == 2
    assert memory.Index([first, second]).pick(line("TROOLI")).id == 2


def _generated(seed: int = 7) -> tuple[list[Memory], list]:
    """Hundreds of memories (payees spaced every way, words, rules on words alone, both directions, many made in the
    same second) and thousands of lines (with a payee written every way, or none, and words that start others)."""
    import random
    rnd = random.Random(seed)
    names = ["trooli", "d smallman", "buy a plan", "buyaplan", "mcdonald s", "mcdonalds", "travis perkins", "tide",
             "angel", "p j", "m meloni", "hmrc shipley", "small man", "a d"] + [f"supplier {k}" for k in range(80)]
    vocab = ["roof", "pay", "payjune", "exp", "longcroft", "longcroft1301", "card", "ref", "flat", "rent", "fee",
             "kindle", "transfer", "faster", "payment", "sevenoaks", "goods", "ltd", "x9", "1301"]
    memories = []
    for k in range(1, 361):
        payee = rnd.choice(names) if rnd.random() < 0.8 else ""
        words = tuple(rnd.sample(vocab, rnd.choice([0, 0, 1, 2]) if payee else rnd.choice([1, 2])))
        memories.append(Memory(id=k, payee=payee_key(payee), words=words,
                               direction=rnd.choice([None, Direction.IN, Direction.OUT]), account_code="7502",
                               made_by="user", how="correction", made_at=f"2026-01-0{rnd.randint(1, 3)}T09:00:00"))
    lines = []
    for _ in range(4000):
        name = rnd.choice(names)
        written = rnd.choice([name.upper(), name.title() + " Ltd", name.replace(" ", ""), f"Mrs {name}", name])
        noise = rnd.sample(vocab, rnd.randint(0, 4)) + [rnd.choice(names).upper() for _ in range(rnd.randint(0, 2))]
        rnd.shuffle(noise)
        description = " ".join([written, *noise]) if rnd.random() < 0.7 else " ".join([*noise, written])
        lines.append(row(description=description, counterparty=written if rnd.random() < 0.6 else None,
                         direction=rnd.choice(["in", "out"]), gross="10.00"))
    return memories, lines


def test_the_index_picks_the_memory_trying_every_memory_picks():
    # Final review I2: matching looks a line's memory up in an Index rather than trying every memory on every line;
    # it must pick the same one.
    memories, lines = _generated()
    index = memory.Index(memories)
    picked = [(memory.pick(memories, tx) or mem(0)).id for tx in lines]
    assert [(index.pick(tx) or mem(0)).id for tx in lines] == picked
    assert sum(1 for k in picked if k) > 1000   # most lines are coded, by memories of every kind
    assert {memory.specificity(m) for m in memories if m.id in set(picked)} == {1, 2, 3}


@pytest.mark.parametrize("payee, words", [("", ("a",)), ("", ("dd",)), ("", ("fp",)), ("", ("ref",)),
                                          ("", ("dd", "ref")), ("TROOLI", ("a",)), ("AMAZON UK", ("k",))])
def test_a_word_too_short_to_tell_lines_apart_cant_be_remembered(payee, words):
    # Final review I3: a rule on the word "a" recoded nearly every line, both ways, in every open year.
    with pytest.raises(InvalidInput, match="too short|4 or more"):
        memory.check(draft(payee=payee, words=words), SETTINGS)


def test_a_short_word_is_fine_beside_a_payee_or_a_longer_word():
    memory.check(draft(payee="M MELONI", words=("pay",)), SETTINGS)
    memory.check(draft(payee="", words=("dd", "rent")), SETTINGS)   # "rent" narrows it
    memory.check(draft(payee="", words=("1301",)), SETTINGS)


# ─── G1 (in-app test, 8 Dec 2026): a generic payee name made a payee-wide memory of hundreds of lines ─────────────

REVOLUT = BusinessSettings(business_type="limited_company", bank_accounts=("1200", "1240"),
                           bank_names={"1200": "Revolut Business", "1240": "Amex Platinum 1234"})


@pytest.mark.parametrize("payee", ["Bank", "BANK", "Transfer", "Card", "Direct Debit", "Faster Payment", "Interest",
                                   "Charges", "Unknown"])
def test_a_generic_banking_name_is_too_wide_for_a_memory_without_words(payee):
    # Green Courier: the reader named 391 lines "Bank"; one Always on a VAT charge moved 348 of them off Bank Charges.
    assert memory.too_wide(payee, SETTINGS) == (f"{payee} is a name on many different kinds of line, so a memory for "
                                                "it needs words that tell this kind apart.")
    with pytest.raises(InvalidInput, match="many different kinds of line"):
        memory.check(draft(payee=payee), SETTINGS)
    memory.check(draft(payee=payee, words=("discounting",)), SETTINGS)


def test_the_clients_own_bank_or_card_provider_is_too_wide_for_a_memory_without_words():
    for payee in ("REVOLUT", "Revolut Ltd", "AMEX"):
        with pytest.raises(InvalidInput, match="many different kinds of line"):
            memory.check(draft(payee=payee), REVOLUT)
    memory.check(draft(payee="REVOLUT", words=("usdt",)), REVOLUT)
    memory.check(draft(payee="REVOLUT"), SETTINGS)   # another client, banking elsewhere: an ordinary payee


def test_a_name_that_only_starts_with_a_banking_word_is_an_ordinary_payee():
    assert memory.too_wide("Bank of Scotland Mortgage", REVOLUT) is None
    memory.check(draft(payee="Bank of Scotland Mortgage", account="2300"), REVOLUT)
    assert memory.too_wide("Revolut Trading Partners", REVOLUT) is None   # the whole name, not a word inside it
    assert memory.too_wide("TROOLI", REVOLUT) is None


# ─── G6 (in-app test, 8 Dec 2026): a memory could code lines to an account the row's Edit refuses ─────────────────

def test_a_memory_cant_code_lines_to_an_account_a_row_cant_be_coded_to():
    # Green Courier: a memory to 2301 (the long-term part of a loan, split at the year end) was kept, though the row's
    # Edit refuses 2301 for the client.
    with pytest.raises(InvalidInput) as refused:
        memory.check(draft(payee="BBLS", account="2301"), SETTINGS)
    assert str(refused.value) == ("Loans Due After One Year can't be chosen on a bank line, so a memory can't code "
                                  "lines to it.")
    memory.check(draft(payee="BBLS", account="2300"), SETTINGS)   # the loan itself
    memory.check(draft(payee="TROOLI", account="7502"), SETTINGS)   # an ordinary cost


def test_a_memory_refuses_what_the_rows_edit_refuses_for_the_same_client(mongo_store):
    # The same rule as the Edit dialog's account list (ledger._choosable_codes), from the client's settings.
    from ledgersync import accounts, ledger
    from ledgersync.models import BankAccount, ClientFields, Owner
    for n, (business_type, banks, owners) in enumerate((
            ("limited_company", 1, ["Ann Smith"]), ("limited_company", 3, ["Ann Smith", "Bob Jones"]),
            ("sole_trader", 1, []), ("partnership", 2, ["Ann Smith", "Bob Jones"]), ("llp", 1, ["Ann Smith", "Cy Lee"]))):
        client = ledger.add_client(mongo_store, ClientFields(
            name=f"Choosy {n}", business_type=business_type, contact_name="Ann",
            owners=[Owner(name=name) for name in owners],
            first_year_end=dt.date(2026, 3, 31), bank_accounts=[BankAccount(name=f"Bank {n}", kind="current") for n in range(banks)]))
        settings = ledger.settings_for(client)
        allowed = set()
        for account in accounts.CHART:
            try:
                memory.check_account(account.code, settings)
                allowed.add(account.code)
            except InvalidInput:
                pass
        offered = ledger._choosable_codes(client)
        assert allowed == offered - set(settings.bank_accounts) - accounts.ALL_BANK_CODES - {accounts.SUSPENSE}


# ─── G4 (in-app test, 8 Dec 2026): a words-only memory made from a card line reached the current account's lines ──

CARD = BusinessSettings(business_type="limited_company", bank_accounts=("1200", "1240"), bank_account="1200",
                        bank_names={"1200": "Current Account", "1240": "Company Credit Card"})


def test_a_memory_on_one_bank_matches_only_that_banks_lines():
    m = mem(words=("received",)).model_copy(update={"bank_account": "1240"})
    on_card = line("PAYMENT RECEIVED - THANK YOU").model_copy(update={"bank_account": "1240"})
    on_current = line("FASTER PAYMENT RECEIVED REF INV 1043").model_copy(update={"bank_account": "1200"})
    unsaid = line("FASTER PAYMENT RECEIVED REF INV 1044")   # no bank of its own: the client's default bank's
    assert memory.matches(m, on_card, "1200")
    assert not memory.matches(m, on_current, "1200")
    assert not memory.matches(m, unsaid, "1200")
    assert memory.matches(m.model_copy(update={"bank_account": "1200"}), unsaid, "1200")
    assert memory.matches(mem(words=("received",)), on_current, "1200")   # no bank: every bank's lines, as before
    assert memory.pick([m], on_current, "1200") is None
    assert memory.Index([m], "1200").pick(on_current) is None
    assert memory.Index([m], "1200").pick(on_card).id == m.id


def test_the_index_picks_what_pick_picks_when_memories_keep_a_bank():
    memories, lines = _generated(seed=11)
    banks = ("1200", "1240", None)
    memories = [m.model_copy(update={"bank_account": banks[m.id % 3]}) for m in memories]
    lines = [tx.model_copy(update={"bank_account": banks[n % 3]}) for n, tx in enumerate(lines)]
    index = memory.Index(memories, "1200")
    assert [(index.pick(tx) or mem(0)).id for tx in lines] == [(memory.pick(memories, tx, "1200") or mem(0)).id
                                                              for tx in lines]


def test_a_memory_on_one_bank_says_so():
    words = MemoryDraft(words=("received",), account_code="2330", how="correction", bank_account="1240")
    assert memory.describe(words, CARD.bank_names) == "lines mentioning received on Company Credit Card"
    assert memory.describe(words) == "lines mentioning received on account 1240"
    assert memory.describe(words.model_copy(update={"bank_account": None})) == "lines mentioning received"
    assert memory.describe(words.model_copy(update={"payee": "trooli", "words": ()}), CARD.bank_names) == \
        "TROOLI on Company Credit Card"


def test_a_memory_can_be_kept_only_for_one_of_the_clients_banks():
    memory.check(MemoryDraft(words=("longcroft",), account_code="2330", how="by_hand", bank_account="1240"), CARD)
    with pytest.raises(InvalidInput, match="isn't one of this client's"):
        memory.check(MemoryDraft(words=("longcroft",), account_code="2330", how="by_hand", bank_account="1210"), CARD)



# ─── Fix round 1 (review of 8 Dec 2026) ──────────────────────────────────────────────────────────────────────────

TIDE = BusinessSettings(business_type="limited_company", bank_accounts=("1200",), bank_names={"1200": "Tide current"})


@pytest.mark.parametrize("payee", ["Tide Bank", "TIDE CARD", "Bank Transfer", "Card Fee", "Direct Debit Payment",
                                   "Faster Payment Transfer"])
def test_a_name_made_of_generic_words_or_the_bank_and_a_generic_word_is_too_wide(payee):
    # Mint 2024-25 (which banks with Tide) has 11 lines named "Tide Bank"; Green Courier 17 named "Bank Transfer".
    assert "many different kinds of line" in memory.too_wide(payee, TIDE)
    with pytest.raises(InvalidInput, match="many different kinds of line"):
        memory.check(draft(payee=payee), TIDE)


@pytest.mark.parametrize("payee", ["Card Factory", "Bank of Scotland Mortgage", "Lloyds Pharmacy", "Tide Pool Cafe"])
def test_a_name_with_a_word_of_its_own_beside_a_generic_one_is_an_ordinary_payee(payee):
    assert memory.too_wide(payee, TIDE) is None
