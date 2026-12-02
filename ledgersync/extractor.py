"""Asks the model for a document's transactions: the prompt, the JSON schema its answer must follow,
and per-row validation."""
import json
import logging
import re
from collections import Counter
from typing import TYPE_CHECKING, List, Literal, Optional

from pydantic import BaseModel, Field, ValidationError, field_validator
from pydantic.json_schema import SkipJsonSchema

from .accounts import choosable, model_accounts
from .errors import ModelError, ModelTimeout
from .models import BOUGHT, DOCUMENT_TYPES, Bought

if TYPE_CHECKING:
    from .tables import Statement

logger = logging.getLogger(__name__)

# Every account a model may name, for any kind of business, as "<code> <name>"; the prompt lists the ones
# for the business being read.
ACCOUNT_CHOICES: tuple[str, ...] = tuple(f"{a.code} {a.name}" for a in model_accounts())
# The document types a model may give; anything else becomes "other" in the adapter.
MODEL_DOCUMENT_TYPES: tuple[str, ...] = tuple(t for t in DOCUMENT_TYPES if t not in ("other", "journal", "write_off"))
# How the prompt names each kind of business (models.BusinessType).
BUSINESS_WORDS = {"limited_company": "limited company", "sole_trader": "sole trader",
                  "partnership": "partnership", "llp": "limited liability partnership"}


class AccountingTransaction(BaseModel):
    """One row as the model returns it; its JSON schema holds the model's answer to this shape."""
    # The docstring above is sent to the model in the schema. model_client.strict_schema makes every
    # field required, so structured output always emits it (null when unknown).

    description: str = Field(..., description="Who was paid or who paid, and what for")
    date: Optional[str] = Field(None, description="YYYY-MM-DD, or null when the document shows no date")
    amount: float = Field(..., description="The money that moved, including VAT, as a positive number")
    direction: Literal["in", "out"] = Field(
        ..., description="in: money into the business's bank account; out: money paid out of it")
    # The schema lists the chart so the model picks from it; any other text still passes here, and the
    # ledger adapter sends it to Suspense for review instead of dropping the row.
    account: str = Field(..., description="The account from the chart of accounts",
                         json_schema_extra={"enum": list(ACCOUNT_CHOICES)})
    vat: Optional[float] = Field(None, description="The VAT amount printed on the document, or null")
    # Never the model's: set when a bank line's VAT is read in code from the file's own VAT columns (a working sheet).
    vat_from_file: SkipJsonSchema[bool] = False
    currency: Optional[str] = Field("GBP", description="Currency code, e.g. GBP")
    # Per receipt or invoice: lets the ledger flag rows that do not add up to the document's total,
    # and a document kept as one row because its VAT could not be divided between accounts.
    document_total: Optional[float] = Field(
        None, description="The printed total of the receipt or invoice this transaction comes from, the same "
                          "on every transaction from that document; null for bank statement or spreadsheet rows")
    document_vat: Optional[float] = Field(
        None, description="The total VAT printed on that receipt or invoice, the same on every transaction from "
                          "it; null when it shows no VAT, and for bank statement or spreadsheet rows")
    # Lets matching see VAT a receipt shows only in its prices, and when it can't be reclaimed with the receipt.
    document_net: Optional[float] = Field(
        None, description="The total before VAT printed on that receipt or invoice (a subtotal or price excluding "
                          "VAT), the same on every transaction from it; null when none is printed, and for bank "
                          "statement or spreadsheet rows")
    cis_deducted: Optional[float] = Field(
        None, description="On an invoice under the Construction Industry Scheme: the CIS deduction printed on it, "
                          "as a positive number; null when none is printed")
    not_vat_invoice: bool = Field(False, description="true when the document says it is not a VAT invoice")
    # Lets the ledger work VAT out of the amount when the document says it is there but not how much.
    vat_stated: bool = Field(False, description="true when the receipt or invoice says VAT is charged or included "
                                                "(the word VAT, a VAT rate, or prices including VAT) for this "
                                                "transaction but prints no VAT amount for it; false otherwise")
    mixed_items: bool = Field(False, description="true when this one transaction covers items at different "
                                                 "VAT rates, or of different accounts, with one VAT total "
                                                 "that cannot be divided between them")
    # Which kind of document the row comes from: the ledger books an unpaid invoice or claim as owed, and
    # leaves a quote, a pro forma or the like for a person to check. Any other text passes here; the
    # adapter treats it as a document that is not a transaction.
    document_type: str = Field("receipt", description="The kind of document this transaction comes from",
                               json_schema_extra={"enum": list(MODEL_DOCUMENT_TYPES)})
    counterparty: Optional[str] = Field(None, description="Who was paid or who paid, as printed: the supplier, "
                                                          "customer, employee or payee; null when not shown")
    # Lets the ledger see a document read twice, such as a reminder repeating a bill's number.
    document_number: Optional[str] = Field(None, description="The number printed on the invoice, credit note, "
                                                             "receipt or claim (its invoice, receipt or transaction "
                                                             "number), the same on every transaction from it; null "
                                                             "when none is printed, and for bank statement rows")
    # What a payroll report's row is owed to, which the adapter turns into the account that holds it.
    owed_to: Optional[Literal["net_pay", "paye_ni", "pension"]] = Field(
        None, description="On a payroll report: what the row is owed to, net_pay (the staff), paye_ni (HMRC) or "
                          "pension (the pension provider); null on every other kind of row")
    # Lets the ledger tell whether the VAT on a receipt can be reclaimed: only a VAT number backs it.
    supplier_vat_number: Optional[str] = Field(
        None, description="The supplier's VAT registration number printed on the receipt or invoice, the same on "
                          "every transaction from that document; null when none is printed")
    # Lets the ledger ask whether a company's purchase was the director's own: its papers name who was billed.
    addressed_to: Optional[str] = Field(
        None, description="Who the receipt or invoice is addressed to (billed to, the customer), as printed: the "
                          "name only, the same on every transaction from that document; null when it names no one, "
                          "and for bank statement rows")
    # Lets the ledger tell a hotel stay in the UK, which carries UK VAT, from one abroad, which carries none.
    abroad: bool = Field(False, description="true when what was bought was supplied outside the UK (a hotel stay, a "
                                            "meal or a service abroad), as the document's address or currency shows; "
                                            "false in the UK or when the document doesn't say")
    # Lets the ledger account for the VAT on a service bought from abroad, which the supplier doesn't charge.
    reverse_charge: bool = Field(False, description="true when an invoice or receipt from a supplier outside the UK "
                                                    "charges no VAT on a service and says the reverse charge applies "
                                                    "or the customer is to account for the VAT")
    # On a bank statement row: the balance printed on its line, so the ledger can check no line was missed or
    # misread. The statement's opening and closing balances come once, with the answer (ExtractedTransactions).
    balance: Optional[float] = Field(None, description="On a bank statement row: the running balance printed on "
                                                       "its line, after it; null when the line shows none, and on "
                                                       "every other kind of row")

    # Lets the ledger tell who a meal was for without asking: one person's sandwich is their own subsistence.
    people: Optional[Literal["one", "several"]] = Field(
        None, description="For food or drink: one when the items are one person's (one meal, one drink, one snack), "
                          "several when they are for more than one person (several meals, drinks or pastries), "
                          "null when it is unclear, and for anything that is not food or drink")
    # Lets the ledger tell who food or drink was likely for, as an accountant does, from what was bought.
    bought: Optional[Bought] = Field(
        None, description="For food or drink, what kind was bought: groceries (from a shop), food_to_go (a coffee, a "
                          "sandwich, a snack, a meal deal), meal_out (a sit-down meal), drinks_out (at a pub or bar), "
                          "catering (food ordered for a group: platters, a buffet, a hospitality order); null for "
                          "anything that is not food or drink")
    # Lets the ledger ask when another account would change the tax or the VAT, and not when only the name differs.
    alternatives: list[str] = Field(
        default_factory=list, description="Up to two other accounts from the chart this could fairly be on, as code "
                                          "and name; an empty list when the account is clear",
        json_schema_extra={"items": {"type": "string", "enum": list(ACCOUNT_CHOICES)}})

    @field_validator("people", mode="before")
    @classmethod
    def _people(cls, v):
        v = v.strip().lower() if isinstance(v, str) else v
        return v if v in ("one", "several") else None

    @field_validator("bought", mode="before")
    @classmethod
    def _bought(cls, v):
        v = "_".join(v.strip().lower().split()) if isinstance(v, str) else v
        return v if v in BOUGHT else None

    @field_validator("alternatives", mode="before")
    @classmethod
    def _alternatives(cls, v):
        return [str(a) for a in (v or [])][:2]

    @field_validator("mixed_items", "not_vat_invoice", "vat_stated", "reverse_charge", "abroad", mode="before")
    @classmethod
    def _flag(cls, v):
        return v.strip().lower() == "true" if isinstance(v, str) else bool(v)

    @field_validator("direction", mode="before")
    @classmethod
    def _lowercase_direction(cls, v):
        return v.strip().lower() if isinstance(v, str) else v

    @field_validator("account", mode="before")
    @classmethod
    def _account_text(cls, v):
        return "" if v is None else str(v)

    @field_validator("document_type", mode="before")
    @classmethod
    def _document_type_text(cls, v):
        return "receipt" if v is None else str(v).strip().lower()

    @field_validator("document_number", mode="before")
    @classmethod
    def _document_number_text(cls, v):
        return None if v is None or isinstance(v, bool) else str(v).strip() or None


class ExtractedTransactions(BaseModel):
    """Top-level shape the model must return; its JSON schema goes to the model client."""
    transactions: List[AccountingTransaction]
    # A bank statement's own balances, given once: repeated on every row, they ran a 60-row statement past the
    # output limit.
    opening_balance: Optional[float] = Field(None, description="On a bank statement: its opening balance (brought "
                                                               "forward) as printed; null when not printed, and for "
                                                               "any other document")
    closing_balance: Optional[float] = Field(None, description="On a bank statement: its closing balance (carried "
                                                               "forward) as printed; null when not printed, and for "
                                                               "any other document")
    # Given once too: whose statement the agent_statement rows are, which the bank line of the net names.
    agent: Optional[str] = Field(None, description="On a letting or managing agent's statement: the agent's name, as "
                                                   "printed; null for any other document")


class TransactionExtractionResult(BaseModel):
    data: List[AccountingTransaction]
    warnings: List[str] = []
    model: Optional[str] = None
    opening_balance: Optional[float] = None   # a bank statement's, as printed
    closing_balance: Optional[float] = None
    agent: Optional[str] = None               # an agent's statement's agent

    @property
    def count(self) -> int:
        return len(self.data)


_FIELDS = AccountingTransaction.model_fields
CODING_BATCH = 50   # lines of a statement read in code per coding request
STALLED_BATCHES = 3   # coding requests in a row gone unanswered, after which the model is taken to have stopped


class CodedLine(BaseModel):
    """How one line of a statement read in code is coded: its figures are the file's, never the model's."""
    n: int = Field(..., description="The line's number, as given")
    account: str = Field(..., description=_FIELDS["account"].description,
                         json_schema_extra={"enum": list(ACCOUNT_CHOICES)})
    counterparty: Optional[str] = Field(None, description="Who was paid or who paid, as the line names them")
    alternatives: list[str] = Field(default_factory=list, description=_FIELDS["alternatives"].description,
                                    json_schema_extra={"items": {"type": "string", "enum": list(ACCOUNT_CHOICES)}})
    bought: Optional[Bought] = Field(None, description=_FIELDS["bought"].description)
    people: Optional[Literal["one", "several"]] = Field(None, description=_FIELDS["people"].description)


class CodedLines(BaseModel):
    """Top-level shape of a coding answer."""
    lines: List[CodedLine]


_ACCOUNT_WORDS = {"current": "a current account", "savings": "a savings account", "credit_card": "a credit card",
                  "petty_cash": "petty cash"}


def _wording(text: str) -> str:
    """A line's words without its references, dates and amounts: the words of three letters or more with no digit."""
    return " ".join(w for w in re.findall(r"[a-z0-9]+", text.lower()) if len(w) > 2 and not any(c.isdigit() for c in w))


class TransactionExtractor:
    """Builds the prompt, calls the model through the model client and validates each row.

    There is deliberately no heuristic fallback: when the model is unavailable the caller gets
    ModelUnavailable / ModelTimeout instead of plausible-looking wrong numbers."""

    def __init__(self, client, business_name: str = "", business_type: Optional[str] = None,
                 bank_codes: tuple[str, ...] = (), owners: tuple[tuple[int, str], ...] = (),
                 related_companies: tuple[str, ...] = ()):
        self.client = client
        self.related_companies = related_companies   # companies under the same ownership as the client
        self.bank_codes = bank_codes   # the client's own bank accounts and cards; () when no client
        self.owners = owners           # its directors, partners or members (accounts.choosable's owners)
        self.business_name = business_name
        self.business_type = business_type   # models.BusinessType, or None when not known

    def extract_accounting_data(self, text_input: Optional[str] = None,
                                images: Optional[List[str]] = None) -> TransactionExtractionResult:
        messages = [{"role": "system", "content": self._instructions()},
                    {"role": "user", "content": self._document(text_input, images)}]
        raw_output = self.client.chat_json(messages, ExtractedTransactions.model_json_schema(), images=images)
        return self._validate_and_parse_json(raw_output)

    def code_statement(self, statement: "Statement", account_kind: Optional[str]) -> TransactionExtractionResult:
        """The rows of a statement read in code (tables.statement): each line's date, amount, direction, balance and
        currency as the file states them, and only its account, payee and alternatives from the model, CODING_BATCH
        lines a request at low thinking. A line the answer leaves out is on Suspense, with a warning. A batch whose
        answer is unusable (empty, not JSON, cut off) is asked again once; if that fails too its lines go on Suspense
        with one warning, and the rest of the file is kept. An answer that stalls (ModelTimeout) is treated the same
        way. Once STALLED_BATCHES batches in a row have gone unanswered, the model is taken to have stopped answering:
        the lines left go on Suspense with one warning, without asking it, and what was coded is kept. A model that
        can't be reached at all (ModelUnavailable) still fails the read."""
        lines, rows, warnings, model = statement.lines, [], [], self.client.model
        stalled = 0   # batches in a row whose answer was unusable
        for start in range(0, len(lines), CODING_BATCH):
            batch = list(enumerate(lines[start:start + CODING_BATCH], start=start + 1))
            if stalled >= STALLED_BATCHES:
                first, last = batch[0][1], lines[-1]
                warnings.append(f"Lines {batch[0][0]} to {len(lines)} ({first.date:%d %b %Y} to {last.date:%d %b %Y}) "
                                f"were not coded: the AI model stopped answering ({STALLED_BATCHES} requests in a row "
                                "went unanswered). They are on Suspense for a person to code, or read the file again.")
                rows.extend(AccountingTransaction(
                    description=line.text, date=line.date.isoformat(), amount=float(line.amount),
                    direction=line.direction, account="9998", currency=line.currency,
                    vat=float(line.vat) if line.vat is not None else None, vat_from_file=line.vat is not None,
                    document_type="statement",
                    balance=float(line.balance) if line.balance is not None else None) for line in lines[start:])
                break
            listed = "\n".join(f"{n} | {line.date.isoformat()} | {line.direction} | {line.amount:.2f} | "
                               f"{f'{line.kind} ' if line.kind else ''}{line.text}"
                               f"{f' | note: {line.note}' if line.note else ''}" for n, line in batch)
            whose = _ACCOUNT_WORDS.get(account_kind or "", "the business's bank account")
            heading = f"{statement.heading}\n" if statement.heading else ""
            messages = [{"role": "system", "content": self._coding_instructions()},
                        {"role": "user", "content": f"A statement of {whose}.\n{heading}"
                                                    f"<lines>\nn | date | in/out | amount | text\n{listed}\n</lines>"}]
            coded, failed = None, None
            for _ in range(2):
                try:
                    raw = self.client.chat_json(messages, CodedLines.model_json_schema(), reasoning_effort="low")
                    coded = self._coded(raw)
                    break
                except (ModelError, ModelTimeout) as exc:
                    failed = exc
            unusable = coded is None
            stalled = stalled + 1 if unusable else 0
            if unusable:
                coded = {}
                warnings.append(f"Lines {batch[0][0]} to {batch[-1][0]} ({batch[0][1].date:%d %b %Y} to "
                                f"{batch[-1][1].date:%d %b %Y}) were not coded: the AI model's answer was unusable "
                                f"twice ({failed}). They are on Suspense for a person to code.")
            else:
                host = getattr(raw, "host", None)
                model = f"{self.client.model} via {host}" if host else self.client.model
            for n, line in batch:
                answer = coded.get(n)
                if answer is None and not unusable:
                    warnings.append(f"Line {n} ({line.date:%d %b %Y}, {line.amount:,.2f}) was not coded by the AI "
                                    "model: it is on Suspense for a person to code.")
                rows.append(AccountingTransaction(
                    description=line.text, date=line.date.isoformat(), amount=float(line.amount),
                    direction=line.direction, account=answer.account if answer else "9998", currency=line.currency,
                    vat=float(line.vat) if line.vat is not None else None, vat_from_file=line.vat is not None,
                    document_type="statement", counterparty=answer.counterparty if answer else None,
                    alternatives=answer.alternatives if answer else [], bought=answer.bought if answer else None,
                    people=answer.people if answer else None,
                    balance=float(line.balance) if line.balance is not None else None))
        rows = self._payees_again(rows, statement, account_kind)
        return TransactionExtractionResult(
            data=rows, warnings=warnings, model=model,
            opening_balance=float(statement.opening_balance) if statement.opening_balance is not None else None,
            closing_balance=float(statement.closing_balance) if statement.closing_balance is not None else None)

    def _payees_again(self, rows: list["AccountingTransaction"], statement: "Statement",
                      account_kind: Optional[str]) -> list["AccountingTransaction"]:
        """The rows, each payee whose lines the batches coded to different accounts coded again, its lines shown to the
        model together: each batch of fifty is coded on its own, so one payee's monthly bill could be coded four ways
        (3D Planning's Trooli broadband: Postage, Software, Subsistence and Suspense). CODING_BATCH lines a request,
        a payee's lines kept together where they fit; an unusable answer keeps the first coding. Where two thirds or
        more of a payee's lines already agree, the rest take their account and the model isn't asked: asked again as a
        whole, it once put all of Beatty Road's leaseholders' service charges, coded Sales, on Rent Income."""
        groups: dict[tuple[str, str], list[int]] = {}
        for i, row in enumerate(rows):
            payee = " ".join(re.sub(r"[^a-z0-9]+", " ", (row.counterparty or "").lower()).split())
            if payee:   # one payee's lines worded alike (references aside) are one kind of thing: a bank is the payee
                # of its fees and of its currency conversions, which are not (2102 Commodities' Revolut)
                groups.setdefault((payee, _wording(statement.lines[i].text)), []).append(i)
        out = list(rows)
        mixed = []
        for ix in groups.values():
            counts = Counter(rows[i].account for i in ix)
            if len(ix) < 2 or len(counts) < 2:
                continue
            top, agree = counts.most_common(1)[0]
            if agree * 3 >= len(ix) * 2:
                for i in ix:
                    if out[i].account != top:
                        out[i] = out[i].model_copy(update={"account": top})
            else:
                mixed.append(ix)
        requests: list[list[int]] = []
        for ix in mixed:
            for start in range(0, len(ix), CODING_BATCH):
                part = ix[start:start + CODING_BATCH]
                if requests and len(requests[-1]) + len(part) <= CODING_BATCH:
                    requests[-1].extend(part)
                else:
                    requests.append(list(part))
        whose = _ACCOUNT_WORDS.get(account_kind or "", "the business's bank account")
        for ask in requests:
            listed = "\n".join(f"{i + 1} | {line.date.isoformat()} | {line.direction} | {line.amount:.2f} | "
                               f"{f'{line.kind} ' if line.kind else ''}{line.text} | first coded {rows[i].account[:4]}"
                               f"{f' | note: {line.note}' if line.note else ''}"
                               for i, line in ((i, statement.lines[i]) for i in ask))
            messages = [{"role": "system", "content": self._coding_instructions()},
                        {"role": "user", "content": (
                            f"Lines of a statement of {whose}, from payees whose lines were coded to different "
                            "accounts. One payee's lines are almost always the same kind of cost or income: code each "
                            "line by what it is, giving a payee's lines the same account unless their own text shows "
                            "they are different things. Each line says the account it was first given: keep the one "
                            "most of a payee's lines were given when it fits what the payee is."
                            "\n<lines>\nn | date | in/out | amount | text\n"
                            f"{listed}\n</lines>")}]
            coded = None
            for _ in range(2):
                try:
                    coded = self._coded(self.client.chat_json(messages, CodedLines.model_json_schema(),
                                                              reasoning_effort="medium"))
                    break
                except (ModelError, ModelTimeout):
                    continue
            for i in ask if coded else []:
                answer = coded.get(i + 1)
                if answer is not None:
                    out[i] = out[i].model_copy(update={"account": answer.account,
                                                       "alternatives": answer.alternatives})
        return out

    def _coding_instructions(self) -> str:
        return ("The lines of a bank or card statement are listed below, each with its number, date, direction and "
                "amount read exactly from the file: never change them. For each line give only its account, its "
                "counterparty (who was paid or who paid), alternatives, bought and people, by the rules below, as "
                '{"lines": [{"n": 1, "account": "...", "counterparty": "...", "alternatives": [], "bought": null, '
                '"people": null}]}, one object per line, n as given. A line may end with a note the client or the '
                "bookkeeper wrote about it: when it says what the money was for or who it was for, code the line by "
                'it. The "transactions" shape the rules end with is not used here.\n\n' + self._instructions())

    def _coded(self, raw: str) -> dict[int, CodedLine]:
        """The coding answer's lines by number; a line that doesn't validate is left out (and so goes to Suspense)."""
        try:
            parsed = json.loads(str(raw).strip())
        except json.JSONDecodeError:
            raise ModelError("The AI model's answer was not valid JSON.", code="ai_output_invalid") from None
        found = {}
        for item in (parsed.get("lines") if isinstance(parsed, dict) else None) or []:
            try:
                line = CodedLine.model_validate(item)
            except ValidationError:
                continue
            found.setdefault(line.n, line)
        return found

    def _instructions(self) -> str:
        """What to extract and how; the document itself travels in a separate message."""
        name = self.business_name
        kind = f"a UK {BUSINESS_WORDS[self.business_type]}" if self.business_type in BUSINESS_WORDS else "a UK business"
        whose = f"{name}, {kind}" if name else kind
        invoices = (f" An invoice issued by {name} is a sale (in); an invoice or receipt addressed to {name} "
                    "is a purchase (out)." if name else "")
        related = ", ".join(self.related_companies)
        sister = (f" Companies under the same ownership as this business: {related}. Money lent to them, borrowed from "
                  "them, repaid by or to them, or paid on their behalf (a note naming them or their project) is 2330 "
                  "Inter-company Loans, not a sale or a cost." if related else "")
        chart = "\n".join(f"{a.code} {a.name}: {a.definition}" for a in choosable(self.business_type, self.bank_codes,
                                                                                     self.owners))
        return f"""You keep the books of {whose}. List each movement of money into or out of the business's bank account that the document records, as a JSON object with a "transactions" array.

Rules:
1. Direction: "in" is money the business received (sales, refunds from suppliers, loans received, capital paid in); "out" is money it paid (purchases, expenses, bills, wages, taxes to HMRC, refunds to customers, the owner's drawings, transfers to savings).{invoices}{sister} A receipt a shop or other supplier gave for something bought from it is a purchase (out) even when it names no customer and prints the word "Sale", which is the shop's sale; it is money in only when it says it is a refund.
2. Document type: give every transaction the type of the document it comes from. "receipt": a till or card receipt, or a ticket, paid when it was issued. "invoice": an invoice or bill asking for payment, even when it says paid, and any document that calls itself a VAT invoice or tax invoice, even one a shop prints with the words "Receipt / VAT Invoice"; a credit note is an invoice with the money going the other way. "expense_claim": an expense claim or expense report. "statement": a bank statement, or bank lines pasted or typed: the statement a bank or card company gives of the business's own account or card, listing its payments to and from everyone. A supplier's own list of what it charged to a card (Transport for London's contactless or Oyster "Payment Statement", a taxi or ride app's trips, a toll or parking account) is not a bank statement, whatever it calls itself: each charge is a receipt of its own, with the type "receipt", the supplier as counterparty, the day it was charged as its date, and the amount charged as its amount and its document_total (where it lists a day's journeys under one charge for that day, the day's charge, not each journey). "agent_statement": a letting or managing agent's statement to the business (a landlord statement), of the rent or other money it collected for the business, the fees and bills it took off, and the net it paid over: give one transaction per item, with what it collected as "in" and each fee or bill it paid as "out", each on the account of what it was for and with who paid or was paid as counterparty; the net it paid over is not a transaction. Give every transaction from it the statement's date, the net paid over as document_total (negative when the business owes the agent), document_vat null, and the agent's name as "agent", once, next to the transactions array. A payment processor's payout report (Stripe, PayPal, Square, SumUp, Zettle, Shopify Payments and the like) is an agent's statement too: the charges or sales it collected are "in" on the sales account, with any VAT it prints, its fees and the refunds it paid are "out", the payout is the net paid over, and the processor is the agent. "payroll": a payroll report or payroll summary from payroll software: give, as separate transactions, all "out" and dated the pay date, the net pay (account 7000, or 7001 for directors) with owed_to "net_pay", the employees' tax and NI (7000 or 7001) with owed_to "paye_ni", the employees' pension (7000 or 7001) with owed_to "pension", the employer's NI (7006) with owed_to "paye_ni" and the employer's pension (7007) with owed_to "pension"; owed_to is null on every other kind of row. A quote, a pro forma invoice, a purchase order, a remittance advice and a supplier's statement of account are not transactions: still list their amounts, with the type "quote", "pro_forma", "purchase_order", "remittance_advice" or "supplier_statement", so a person can check them. A hire purchase, lease, finance or loan agreement is not a transaction either: give ONE row for the amount financed or lent, with the type "finance_agreement"; its deposit, repayments and interest are on the bank statement, and are not transactions here. Give as counterparty who was paid or who paid, as printed: the supplier, the customer or the payee. On a receipt the supplier is the business whose name is printed at the top, never the person who served (a server, waiter or cashier named on it). Give who the receipt or invoice is addressed to (billed to), when it names anyone, as addressed_to: the name only. Give the number printed on the document (its invoice, credit note, receipt, transaction or claim number) as document_number on each of its transactions; a reminder or a copy of a document keeps the original's number. Bank statement rows have none. Give the supplier's VAT registration number, when the document prints one, as supplier_vat_number on each of its transactions; null when none is printed.
3. A receipt or an invoice is recorded whether it is still to be paid or already paid (an amount due of 0.00 means it has been paid, not that there is nothing to record). Give one transaction per account, not per item: add together the items that belong to the same account, so a receipt or invoice whose items all belong to one account is ONE transaction for its total, including VAT. When its items belong to different accounts, give one transaction per account for that account's share of the total, including its VAT, but only if the VAT can be divided between them (it is shown per item, or no VAT is shown). If the document shows a single VAT total that cannot be divided, give ONE transaction for the total on the account of the biggest items and set mixed_items to true. When the items are at different VAT rates and the VAT is printed only as one total or per rate, give ONE transaction for the total on the account of the biggest items and set mixed_items to true. Never divide one rate's VAT between accounts. The transactions from one document add up to its total: give that printed total as document_total, and its printed VAT total as document_vat (null when none is shown), on each of them. Subtotals, discounts, cash tendered, change, card-payment, amount-paid and amount-due lines, and payment instructions, are not transactions. A till summary or Z-reading (a day's or a week's takings) is a receipt with the money coming in: give its sales as one transaction, or one per VAT rate when it prints them, described as "Till takings" with the day or week. Give nothing else from it: the cash banked, the card total, the cash kept and the float it prints say where the takings went, and are not transactions.
4. An expense claim or expense report lists separate expenses, each with its own receipt, date and payee. Give one transaction per expense line, copying that line's date, payee, amount and the VAT printed on that line. List every line, even when its payee or amount repeats another line or a note queries it. Never add expense lines together, even when they belong to the same account. Subtotals and the claim total are not transactions. Give the grand total printed on the claim as document_total on every line; null when the claim prints no total. Never add the lines up to make one. document_vat is null, because each line carries its own VAT. The counterparty of every line is the person claiming, not the shop. Before answering, add up your lines and compare them with each subtotal and the total printed, if any, and count them against any number of lines printed: if they don't agree, you have probably missed a line, often the last one before a subtotal, so look again and add it. Never add a line that isn't printed: when every printed line is listed and they still don't agree, leave them as printed.
5.A bank statement or spreadsheet has one transaction per payment row. The amount is the money that moved, as a positive number; take the direction from the paid in / paid out columns or the sign. Balances and totals are not transactions, and document_total and document_vat are null. On a bank statement, give the balance printed on each line as balance, and give the statement's opening balance (brought forward) and closing balance (carried forward) as opening_balance and closing_balance once, next to the transactions array; use null for any it does not print. An overdrawn balance (shown with OD, D or a minus sign) is negative.
6. Account: choose by what was bought and why, not by the shop, because most shops sell many kinds of things. On a receipt or invoice, go by the items listed. On a bank line that names only the payee, go by what that kind of business usually sells to a business like this one. Describe each item as the document words it; never guess what kind of thing a product name is. Equipment and furniture accounts (0020 to 0055) are for things kept for over a year that cost £100 or more: a cheaper item (a cable, a mouse, a charger) is a cost, on the account of its kind. Goods bought to give away to customers or carrying the business's name (promotional items) are 6201 Advertising and Marketing. Use "9998 Suspense" when the payee could be selling almost anything (such as an online marketplace or a department store) and nothing says what was bought, or when no account below fits. On a bank statement, net pay to staff is coded 2220 Net Wages, payments to HMRC for PAYE and NI 2210, and payments to the pension provider 2230. Money paid in by a payment processor (a payout from Stripe, PayPal, Square, SumUp, Zettle, Shopify, GoCardless, Amazon, eBay or Etsy) is 1250 Payment Processor Clearing, not a sale: it is sales less the processor's fees. A card line at a cash machine is cash taken out: 1230 Petty Cash. Such a line often names a bank and a place (such as LOYD, HSBC, NWB or LINK) or a fee for the withdrawal; don't guess another kind of business from it. Give as alternatives up to two other accounts from the chart the transaction could fairly be on, when what was bought or why leaves it open (a meal could be Subsistence, Staff Welfare or Entertainment depending on who ate); an empty list when the account is clear. For food or drink, give bought: "groceries" for a shop's groceries or provisions, "food_to_go" for a coffee, sandwich, snack or meal deal to take away, "meal_out" for a sit-down meal, "drinks_out" for drinks at a pub or bar, "catering" for food ordered for a group (platters, a buffet, a hospitality order); null for anything else. For food or drink, give people: "one" when the items are one person's (one meal, one sandwich, one drink, one snack), "several" when they are for more than one person (several meals, several drinks, platters, pastries for a group, rounds); null when you can't tell, and for anything that is not food or drink.
7. VAT: the VAT amount printed on the document for that transaction, or null when none is printed. Never calculate VAT. The amount is what was charged or paid in all, VAT included: when a receipt prints the amount charged with its VAT on a line under it (Charged Amount £12.00, VAT £2.00), the VAT is part of that amount, so the amount is £12.00; never add the VAT to an amount charged or paid. When a receipt or invoice prints its total before VAT (a subtotal or price excluding VAT), give it as document_net; never work it out. When it says it is not a VAT invoice, set not_vat_invoice to true. When it says VAT is charged or included (the word VAT, a VAT rate, or prices that include VAT) but prints no VAT amount for the transaction, leave vat null and set vat_stated to true; printing only a VAT registration number is not saying so. When an invoice takes a Construction Industry Scheme (CIS) deduction off its total, the amount is the amount due after the deduction, document_net is the total before VAT and before the deduction, and the deduction is cis_deducted. When a supplier outside the UK charges no VAT on a service and the document says the reverse charge applies (or that the customer accounts for the VAT), set reverse_charge to true; never for goods. When what was bought was supplied outside the UK (a hotel stay, a meal or a service abroad, as the address or the currency shows), set abroad to true; false in the UK or when the document doesn't say.
8. Dates are UK format (DD/MM/YYYY): "03/09/2026" is 3 September 2026, written "2026-09-03". Use null when there is no date.
9. If there are no transactions, return {{"transactions": []}}.

Chart of accounts:
{chart}

Answer with JSON only, in this shape (one object per transaction):
{{"transactions": [{{"description": "who was paid or who paid, and what for", "date": "YYYY-MM-DD" or null, "amount": 12.50, "direction": "in" or "out", "account": "<code> <name> from the chart, e.g. 7502 Telephone and Internet", "vat": 2.08 or null, "currency": "GBP", "document_total": 12.50 or null, "document_vat": 2.08 or null, "document_net": 10.42 or null, "cis_deducted": null, "not_vat_invoice": false, "vat_stated": false, "mixed_items": false, "document_type": "receipt", "counterparty": "who was paid or who paid", "document_number": "INV-1042" or null, "supplier_vat_number": "GB123456789" or null, "addressed_to": "who it is addressed to" or null, "reverse_charge": false, "abroad": false, "owed_to": "net_pay" or "paye_ni" or "pension" or null, "balance": 1250.00 or null, "people": "one" or "several" or null, "bought": "groceries" or "food_to_go" or "meal_out" or "drinks_out" or "catering" or null, "alternatives": ["7504 Office Stationery"] or []}}], "opening_balance": 1500.00 or null, "closing_balance": 980.50 or null, "agent": "the agent's name" or null}}"""

    @staticmethod
    def _document(text_input: Optional[str], images: Optional[List[str]]) -> str:
        if images:
            return f"The document is attached as {len(images)} image(s)."
        return f"<document>\n{text_input or ''}\n</document>"

    def _validate_and_parse_json(self, raw_text: str) -> TransactionExtractionResult:
        """Parses the model output. Rows that fail validation become warnings, not a failed batch."""
        cleaned = raw_text.strip()
        fenced = re.search(r"```(?:json)?\s*([\s\S]*?)\s*```", cleaned)
        if fenced:
            cleaned = fenced.group(1).strip()
        try:
            parsed = json.loads(cleaned)
        except json.JSONDecodeError:
            raise ModelError("The AI model's answer was not valid JSON.", code="ai_output_invalid") from None
        rows = parsed.get("transactions") if isinstance(parsed, dict) else parsed
        if not isinstance(rows, list):
            raise ModelError("The AI model's answer did not contain a list of transactions.",
                             code="ai_output_invalid")

        valid, warnings = [], []
        for number, row in enumerate(rows, start=1):
            try:
                valid.append(AccountingTransaction.model_validate(row))
            except ValidationError as exc:
                reasons = "; ".join(f"{'.'.join(str(p) for p in e['loc']) or 'row'}: {e['msg']}"
                                    for e in exc.errors())
                warnings.append(f"Row {number} skipped ({reasons}).")
        if warnings:
            logger.info("Skipped %d invalid row(s) from the model", len(warnings))
        top = parsed if isinstance(parsed, dict) else {}
        # Which host read it, when the answer names one: kept with the upload, so a host that misreads can be found.
        host = getattr(raw_text, "host", None)
        model = f"{self.client.model} via {host}" if host else self.client.model
        return TransactionExtractionResult(data=valid, warnings=warnings, model=model,
                                           opening_balance=_number(top.get("opening_balance")),
                                           closing_balance=_number(top.get("closing_balance")),
                                           agent=str(top.get("agent") or "").strip() or None)


def _number(value) -> Optional[float]:
    """A balance the model gave, or None when what it gave is not a number."""
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None
