"""The learning test's arithmetic, on lines built here (no private data needed)."""
import datetime as dt

from eval.memory_learning import learn
from ledgersync.models import BusinessSettings

START = dt.date(2023, 4, 1)
SETTINGS = BusinessSettings(business_type="limited_company", bank_accounts=("1200",), bank_account="1200")


def line(date, payee, expected, coded, out="10.00", description=None, verdict=None):
    return {"account": "bank", "date": date, "description": description or f"{payee} ref 1", "paid_out": out,
            "paid_in": "", "counterparty": payee, "expected": expected, "coded": coded,
            "verdict": verdict or ("same" if expected == coded else "different")}


FIVE = [
    line("10/04/2023", "TROOLI", "7502", "7501"),
    line("15/05/2023", "SHELL", "7400", "7400"),
    line("12/09/2023", "TROOLI", "7502", "7501"),
    line("20/09/2023", "ACME", "7400", "7501"),
    line("25/10/2023", "SHELL", "7400", "7400"),
]


def test_a_correction_in_the_first_months_codes_the_later_lines():
    r = learn(FIVE, START, SETTINGS)
    assert r.lines_later == 3
    assert r.before == 1 / 3
    assert r.after == 2 / 3
    assert (r.changed, r.fixed, r.worse, r.memories) == (1, 1, 0, 1)
    assert r.changed_without_memory == 0


def test_a_payee_the_app_already_got_right_makes_no_memory():
    r = learn([FIVE[1], FIVE[4]], START, SETTINGS)
    assert r.memories == 0 and r.changed == 0 and r.before == r.after == 1.0


def test_a_memory_to_a_bank_account_is_refused_not_applied():
    lines = [line("10/04/2023", "TROOLI", "1200", "7501"), line("12/09/2023", "TROOLI", "1200", "7501")]
    r = learn(lines, START, SETTINGS)
    assert (r.memories, r.refused, r.changed) == (0, 1, 0)
    assert r.after == r.before == 0.0


def test_lines_without_an_expected_account_or_a_pairing_are_left_out():
    lines = FIVE + [line("01/12/2023", "X", "", "9998"),
                    line("02/12/2023", "Y", "7400", "7400", verdict="not found in the app"),
                    line("03/12/2023", "Z", "9998", "7400", verdict="accountant left in Suspense")]
    assert learn(lines, START, SETTINGS).lines_later == 3


def test_a_payee_coded_two_ways_gets_memories_by_words():
    lines = [line("10/04/2023", "D SMALLMAN", "7300", "7501", description="D SMALLMAN roof repair"),
             line("11/04/2023", "D SMALLMAN", "7200", "7501", description="D SMALLMAN van service"),
             line("12/04/2023", "D SMALLMAN", "7300", "7501", description="D SMALLMAN roof again"),
             line("13/04/2023", "D SMALLMAN", "7200", "7501", description="D SMALLMAN van tyres"),
             line("12/09/2023", "D SMALLMAN", "7300", "7501", description="D SMALLMAN roof leak"),
             line("13/09/2023", "D SMALLMAN", "7200", "7501", description="D SMALLMAN van wash")]
    r = learn(lines, START, SETTINGS)
    assert r.memories == 2 and r.fixed == 2 and r.worse == 0 and r.after == 1.0


def test_a_memory_takes_the_direction_of_the_line_it_comes_from():
    refund = line("12/09/2023", "TROOLI", "7501", "7501")
    refund.update(paid_out="", paid_in="10.00")
    lines = [line("10/04/2023", "TROOLI", "7502", "7501"), line("12/09/2023", "TROOLI", "7502", "7501"), refund]
    r = learn(lines, START, SETTINGS)
    assert (r.memories, r.fixed, r.worse, r.changed) == (1, 1, 0, 1)


def test_the_first_months_end_on_the_same_day_of_the_month_three_months_on():
    start = dt.date(2024, 9, 29)
    lines = [line("28/12/2024", "ACME", "7400", "7501"), line("29/12/2024", "ACME", "7400", "7501")]
    r = learn(lines, start, SETTINGS)
    assert (r.lines_later, r.fixed, r.memories) == (1, 1, 1)   # the 28th teaches, the 29th is scored


def test_a_payee_paid_and_paying_gets_a_memory_for_each_direction():
    receipt = lambda d: {**line(d, "ACME", "4900", "7501"), "paid_out": "", "paid_in": "10.00"}
    lines = [line("10/04/2023", "ACME", "7400", "7501"), receipt("11/04/2023"),
             line("12/09/2023", "ACME", "7400", "7501"), receipt("13/09/2023")]
    r = learn(lines, START, SETTINGS)
    assert (r.memories, r.fixed, r.worse, r.after) == (2, 2, 0, 1.0)


def test_more_than_99_memories_are_made_in_order():
    lines = [line("10/04/2023", f"SHOP{chr(97 + n // 26)}{chr(97 + n % 26)}", "7400", "7501") for n in range(130)]
    assert learn(lines, START, SETTINGS).memories == 130
