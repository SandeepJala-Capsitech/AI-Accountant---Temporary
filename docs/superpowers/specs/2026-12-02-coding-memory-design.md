# Coding memory: a correction made once is right the next time

Status: design, for the user's approval. 2 Dec 2026.

## Why

The accountants' workbooks run (`docs/superpowers/issues/2026-12-01-workbook-run-issues.md`) left one kind of error
no booking rule can fix: the model doesn't know what some businesses are, or how a particular client treats them.
Trooli (broadband) was coded Postage on one of 3D Planning's Tide accounts and Software on the other; NEST (pension)
Software; a golf club Travel; Avanti's monthly "M MELONI PAY" transfers salary, where the accountant uses the
director's loan account; 4 Green 1 Red's "ABDULLAH M / START UP" money shares, where the client says it is a loan.
Today a person fixes such a line and the app forgets: the next statement, the next month, the next client gets the
same mistake. The user wants the app to be unsure the first time and right every time after.

What success looks like: once a person has said where a payee's lines go for a client, every later line of that payee
for that client is coded that way, in every statement and year, without asking again; a payee the firm has taught on
other clients is coded well the first time for a new one; and no line is ever coded by a memory nobody approved.

## Goals

- A person's correction can be kept, with one click, as a rule for the client: "always code these lines to this
  account".
- Kept rules apply to every open year of the client, to lines read before the rule and after it, from any statement.
- What the firm has taught on its clients helps the model code a payee it hasn't seen for this client.
- Every line coded by a memory says so, and which memory; any memory can be changed or forgotten, and forgetting it
  puts its lines back as the model read them.
- It keeps working as the app grows: more clients, more firms, more kinds of document, other models.

## Non-goals (this design)

- Learning amounts, dates, VAT or splits: a memory sets the account only (VAT treatment is a later addition, below).
- Memories for documents other than bank and card lines in phase 1 (receipts and invoices later: the same match works
  on a supplier's name).
- Telling 3D Planning's sister companies' spending on a shared card apart: the same shops serve all of them, so no
  rule on the line can; that needs the card member, which the statement doesn't give.

## Anti-goals: a failure even if it works

- Learning silently. A one-off correction (one Amazon order to equipment) must never become a rule nobody approved.
- A memory overriding a person's own choice on a row, or reaching into a closed year.
- One firm's clients' knowledge reaching another firm's.
- A wrong memory spreading unseen: a memory nobody can find, or whose lines can't be put back.

## What exists today

- A row's account a person changed is marked as theirs when rows load (`store_mongo`: `account_chosen` is true when
  the original account differs from the current one). Every rule added on 1 Dec leaves such a row alone.
- Every change is logged with who made it (`user`, `rules`, `agent:<model>`) and what it was before and after
  (`ChangeDraft`); the upkeep recomputes and the AI review notices on new changes.
- Some rules apply overlays at matching time, on every recalculation, without storing anything on the row: HMRC
  accounts, transfers, shares, VAT for an unregistered client (`matching.match`, fed by `BusinessSettings`, which
  `books._Books.settings` builds). Removing such a rule simply stops it applying. Others recode a line once, when it is
  read, and store the result as the row's account: related companies and the firm's fees (`adapter._recoded`).
- `coding.py` flags a supplier's bill that is off the supplier's usual account (`unusual_account`) and suggests the
  usual one, within one client, for a person to apply. Memory is the next step: what a person confirms is applied.
- `extractor.code_statement` codes 50 lines a request, then makes a payee's lines agree within the statement
  (`_payees_again`, with `_wording`: a line's words without references).

## Approaches considered

| Approach | Verdict |
|---|---|
| Learn silently from what people did (Xero's "Memory" suggestions) | No: a one-off becomes a rule nobody approved (anti-goal) |
| Rules a person writes by hand (QuickBooks bank rules, Dext supplier rules) | Safe but unused: nobody writes rules for 300 payees |
| **Rules made from a correction, confirmed with one click** | **Chosen, the core**: predictable, auditable, model-independent |
| **The client's confirmed codings shown to the model while it codes** | **Chosen, as a helper**: covers payees a rule doesn't match exactly |
| **Firm-wide hints drawn from all clients' confirmed rules** ("3 clients code Trooli to Telephone and Internet") | **Chosen, hints only**: gets a new client's Trooli right the first time; never sets an account itself |
| Match "similar" descriptions by embeddings | Later, behind the same design: harder to explain, new infrastructure |
| Retrain the model on corrections | No: slow, costly, can't forget one bad correction, and the same payee rightly differs by client |
| A hand-kept list of UK payees | No: never finished; firm hints grow the same list from real corrections |
| Free-text notes per client for the model | Later: hard to apply exactly or audit; keyword rules cover the cases seen ("lines mentioning Longcroft") |
| **Seed a new client's rules from last year's working papers** (an Accounts Head column, as in the workbooks) | **Chosen, phase 3**: the fastest route to a well-coded first year |

The choice was the builder's (the user asked for the best approach); the user agreed to a confirmed, per-client
memory with firm-wide hints, and the safeguards below.

## The design

### 1. What a memory is

A memory belongs to one client and says: lines that match go to this account.

```
Memory
  id, client_id, firm_id (one firm today; carried so hints never cross firms later)
  match:
    payee        the payee, as the row's counterparty names it, normalised (lowercase, words only, company suffixes
                 dropped, as payees._words); a line matches when its own payee is that whole name, spaces
                 ignored ("TROOLI LTD" and "Trooli Limited" are one payee, "buy a plan" and "BUYAPLAN" too, "tide"
                 is not "Zoom ... Tide Card"); a line with no payee matches on the name as a run of whole words of
                 its description
    words        optional: words the line's text must hold ("roof", "pay", "longcroft"), when a payee's lines are of
                 different kinds, or for a keyword rule with no payee; each must start a word of the line, so
                 "longcroft" matches "Longcroft1301" and "LongcroftAppliance", and "pay" matches "PAYJUNE"; no
                 word of one letter, and a keyword rule needs one of 4 letters or digits or more (below)
    direction    "out", "in" or either
    bank_account optional: the client's bank or card whose lines alone it matches; a keyword rule made from a line
                 keeps the line's (in-app test G4, 8 Dec 2026); none: every bank's lines, as every memory kept before
  account_code   where matching lines go
  made_by, made_at, from_row (the row it was made from, if any), how ("correction", "question", "chat", "by hand",
  "imported")
  forgotten_at   set when forgotten: kept for the record, applies to nothing
```

A payee rule (payee, optionally words) is what a correction makes. A keyword rule (words only, no payee: "lines
mentioning LONGCROFT go to Inter-company Loans") is made by hand on the client's memory list, because it reaches
across payees.

### 2. Where it applies

- **On every recalculation**, as the first overlay of `matching.match`, before the other recode rules: the client's
  memories reach matching through `BusinessSettings` (as related companies and the taxes owed do), loaded by
  `books._Books.settings`. A matching bank or card line that no person has coded (`account_chosen` false; a person
  who sets a line's account, even back to the one read, makes it theirs: `account_set`) takes the
  memory's account, is normalised again (its VAT follows the new account), and carries an info issue `remembered`
  naming the memory ("Coded as you said on 12 Nov 2026: TROOLI LTD → Telephone and Internet"). The line is then
  treated as chosen by a person for the rest of matching, so the HMRC, shares, VAT and transfer rules leave it alone.
  Nothing is written to the row: forgetting the memory stops the overlay, and the line is as the model read it again.
- **While a statement is read**, the coding request for each batch carries the client's memories and the firm's hints
  for the payees whose words appear in that batch's lines (at most 20 a request), as examples: "TROOLI LTD: this
  client codes it 7502 Telephone and Internet", "TROOLI LTD: 3 of the firm's clients code it 7502". The overlay would
  correct the client's own payees anyway; the examples are for payees no rule matches exactly (another spelling, a
  new bank) and, through the firm's hints, for a client that hasn't been taught yet.

Order, first wins:

1. a person's choice on the row;
2. a transfer that both of the client's statements show (the money's own record: a memory about who a payee is must
   not pull a real transfer out of its pair; 3D Planning's sister companies paid some Amex repayments and Tide paid
   others, all worded alike). Matching pairs transfers before it applies memories, and a paired line is left alone;
3. the client's memories, the most specific first (below);
4. the other rules (HMRC, shares, VAT for an unregistered client, unmatched transfers), and those applied when a line
   is read (the firm's fees, related companies), which a memory overrides because it runs later, on the stored
   account;
5. the model's coding, helped by the examples.

When several of the client's memories match a line, the most specific wins: a payee rule with words, then a keyword
rule, then a plain payee rule; between two of the same kind, the newest (of two made in the same second, the one made
last). So "lines mentioning LONGCROFT go to
Inter-company Loans" beats "TRAVIS PERKINS goes to Repairs" on a TRAVIS PERKINS LONGCROFT line, and "D SMALLMAN lines
mentioning ROOF go to the director's account" beats "D SMALLMAN goes to Sales". A new memory that would change lines
another memory codes says so when it is made ("this also recodes 3 lines your LONGCROFT rule codes"), and the memory
list marks memories that overlap.

`matching._one_sided_transfers` today recodes a line a person coded when the other statement shows the transfer,
unlike the two transfer rules added on 1 Dec: it is brought into line, so a person's choice wins there too.

A closed year keeps its figures: its lines are coded by the memories in force when it closed (made by then and not
forgotten by then), whatever is made or forgotten since; an open year's by the memories in use. Reopening a year
applies the client's memories as they are then (as the document rules already do).

### 3. What can't be remembered

- An account that is one of the client's own banks or cards (transfers pair by the statements), Suspense, an
  account the client's business type can't use, or any other account the row's Edit refuses for the client (the same
  list, `accounts.choosable`: "Loans Due After One Year can't be chosen on a bank line, so a memory can't code lines
  to it.", in-app test G6).
- A payee that sells everything (Amazon, eBay, PayPal, supermarkets, Costco, Argos: a list in `payees`), unless the
  rule has words that narrow it: the user's ruling of 1 Dec keeps asking for these.
- A payee left with nothing once its generic banking words are taken out ("Bank", "Transfer", "Card", "Bank
  Transfer", "Card Fee", "Direct Debit", "Interest", "Charges", "Unknown", ...: `memory.GENERIC_NAMES`), or left with
  only one of the client's own banks or card providers (a word of its bank and card accounts' names: "REVOLUT" for a
  client banking with Revolut Business, "Tide Bank" for one banking with Tide), unless the rule has words: "Bank is a name on many different kinds of line, so a memory for it needs words that tell this kind
  apart." Green Courier's reader named 391 lines "Bank", and one Always moved 348 of them off Bank Charges (in-app
  test G1). "Card Factory" and "Bank of Scotland Mortgage" are ordinary payees.
- A payee rule the model's payee can't anchor (no counterparty on the row): it is offered as a keyword rule instead.
- A word of one letter, which starts a word of nearly every line; and a keyword rule with no word of 4 letters or
  digits or more ("dd", "fp", "ref" start words of lines of every kind, from every payee). Beside a payee, "pay" is
  fine.

### 4. Making a memory

Only on a person's word, never on the model's or the AI review's own judgement.

- **Correcting a line** (the row panel or the edit dialog): after a person changes a bank or card line's account, the
  panel asks, in one line under the row: *Always code TROOLI LTD lines to Telephone and Internet for Avanti?*
  **Always** / **Just this once**, with how many other lines of the open years would change ("and 11 other lines this
  year"). If the payee's lines read differently (some mention ROOF, some don't), it offers the narrower rule too:
  *only TROOLI lines mentioning ROOF*. Always makes the memory and recodes those lines through the overlay.
  Since the in-app test on the workbooks (8 Dec 2026):
  - the offer names the accounts those lines are on now, most first (`from_accounts`): "That's this line and 9 other
    lines in the open years, now on Bank Charges (7) and Suspense (2)." (G2);
  - the words offered come first when they split the payee's lines by account: those the payee's other lines on an
    account other than the row's own (as the app had it) and the one chosen lack, then those other lines hold too,
    fewest first, so the narrower memory errs to asking, and last those only the row holds (G2; the fewest-first
    order since the final in-app run, where "charge" came before "vat" on Green Courier's "V.A.T. Charge" line);
  - a short form written with dots is one word ("V.A.T." is "vat"), for the words offered and the words a memory
    matches (`memory.line_words`); whole names are still matched on the line's own tokens;
  - no word of web, card or payment noise is offered ("www", "gbr", "amzn", "received": `matching.CHOICE_NOISE`),
    and for a shop that sells everything only words at most half its lines hold (HMRC and a name on many kinds of
    line are offered every other word: the word that tells a kind of "Bank" line apart is often one most of them
    hold, "discounting" on 301 of Green Courier's 391); the page chooses no word for the person (G3);
  - a keyword rule made from a line is kept for that line's bank or card: "lines mentioning interco on Company
    Credit Card" (G4). Update the memory keeps the memory's own bank, or none. By hand, the form's "On" chooses any
    account or one bank or card.
- **Answering a question about an account** (the to-do list's account questions): the answer offers the same
  Always / Just this once.
- **In the chat**: when the person says "always" or "from now on", the agent makes the memory (a new tool,
  `remember_coding`); it never makes one unasked. Its prompt says so.
- **By hand** on the client's memory list: payee or keyword rules. Save first says what the memory would do (the
  open-year lines it recodes and the memories it takes them from); a second press keeps it.
- **From last year's working papers** (phase 3): an uploaded working sheet with an accounts-head column proposes one
  memory per payee and head, listed for a person to accept or drop, never applied before that.

Each of these is a change in the log (`memory_made`, actor `user`), so the upkeep and the AI review see it.

### 5. Changing and forgetting

- The client's **memory list** (a section of the client's page): each memory, what it matches, the account, who made
  it and when, how many lines it codes now; **Change** and **Forget**. Forgetting is a logged change
  (`memory_forgotten`); its lines go back to the model's coding at the next recalculation, and any question they raise
  is asked again.
- **A contradiction is asked about, not kept silently**: when a person codes a remembered line to another account,
  the panel asks *Update the memory to Office Stationery* / *Just this line*. "Just this line" leaves the memory, and
  the row stays the person's (a person's choice wins).
- A memory whose lines a person has overridden more than once is listed as "often overridden" on the memory list.
  From the second time, the line's own question says so too ("People have coded its lines otherwise 5 times.",
  counted over the open years, this line among them) and offers a third answer, **Forget this memory**, which asks
  first, as the row's Forget does ("Forget the memory TROOLI → Telephone and Internet? Its 12 lines go back to how
  the app codes them without it."); the person's change of the line stands. It is offered too whenever Update the
  memory is refused (an old memory today's rules refuse), with the refusal said beside the answers. Green Courier's "Bank" memory was overridden 62 times in three months (in-app test G5).

### 6. Firm-wide hints

- Worked out from the firm's clients' memories: for a payee, the accounts its memories send it to and on how many
  clients. Not a separate store to keep up: a query over the memories (an index on the normalised payee), cached
  later if the number of clients makes it slow.
- Used only as examples in the coding request (section 2), and on the row panel as a suggestion for a line no memory
  codes ("3 other clients code TROOLI LTD to Telephone and Internet: use it?"). A hint never sets an account itself.
- Only payees with memories on at least two clients, and only when they agree on one account, are hints; a payee
  coded differently by different clients (a retailer's stock, a consultancy's costs) gives none.
- The firm's own fee names (`LEDGERSYNC_FIRM_FEE_NAMES`) stay a setting: they are the firm's, not learned.

### 7. Growth

- **More clients**: the overlay is a lookup per line (by normalised payee: `memory.Index`; 330 memories on 7,800 lines
  take 0.2 seconds, where trying each memory on each line took 8.7); the hints a query with an index, cacheable.
- **More firms**: every memory carries the firm; hints never cross it.
- **Other documents**: the match is on the payee and words, so receipts and invoices can use it later (a supplier's
  usual account), and VAT treatment can be added to a memory as a second action.
- **Other models**: memories are rules, not training; a new model gets them as they are.
- **Fuzzier matching**: an embedding match can be added later as one more way a memory matches, behind the same list,
  overlay and provenance.

### 8. Measuring it

- The workbook runs become the check: the scorer (`scripts/compare.py` in the run's working files) already compares
  every line with the accountant's coding.
- A learning test on the same workbooks: make memories from the accountant's coding of each client's first three
  months, as if a person had corrected those lines, and score months four to twelve against the run without them.
  Success: the same-account rate on months four to twelve rises, and no line the memories don't match changes.
- In the app: the overview says how many lines memories coded this year, and the memory list how many each codes.

Result of the learning test (`python -m eval.memory_learning eval/private/workbooks`; the first three months of each
year, to the same day three calendar months on, make the memories, each in the direction of the line it comes from;
the rest are scored; `before` and `after` are the share of later lines coded as the accountant coded them; later
lines the app coded to the client's own bank accounts are transfers, which matching protects when both statements
show them, so they are left out and counted as `skipped_transfers`):

| company | lines_later | before | after | changed | fixed | worse | changed_without_memory | memories | refused | skipped_transfers |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 2102-commodities | 16 | 100.0% | 93.8% | 1 | 0 | 1 | 0 | 2 | 1 | 0 |
| 3am-an | 263 | 49.4% | 61.2% | 31 | 31 | 0 | 0 | 6 | 2 | 0 |
| 3d-planning | 1064 | 25.8% | 49.7% | 306 | 279 | 25 | 0 | 129 | 16 | 10 |
| 4green1red | 173 | 57.2% | 69.9% | 22 | 22 | 0 | 0 | 27 | 0 | 70 |
| avanti-cic | 270 | 45.2% | 50.4% | 14 | 14 | 0 | 0 | 8 | 9 | 0 |
| beatty-2025 | 59 | 27.1% | 74.6% | 37 | 28 | 0 | 0 | 3 | 0 | 0 |
| beatty-2026 | 40 | 22.5% | 90.0% | 27 | 27 | 0 | 0 | 5 | 0 | 0 |
| green-courier | 5387 | 81.0% | 88.8% | 416 | 416 | 0 | 0 | 119 | 8 | 425 |
| jen-c-events | 52 | 46.2% | 51.9% | 3 | 3 | 0 | 0 | 3 | 0 | 0 |
| lumiadd | 206 | 71.8% | 81.1% | 19 | 19 | 0 | 0 | 14 | 2 | 0 |
| mint-2024-25 | 47 | 66.0% | 85.1% | 9 | 9 | 0 | 0 | 1 | 0 | 0 |
| mint-2025-26 | 81 | 77.8% | 85.2% | 6 | 6 | 0 | 0 | 3 | 1 | 0 |
| pitch-direct | 34 | 79.4% | 85.3% | 2 | 2 | 0 | 0 | 5 | 0 | 0 |
| TOTAL | 7692 | 69.2% | 80.0% | 893 | 856 | 26 | 0 | 325 | 39 | 505 |

Across 7,692 later lines the same-account rate rises from 69.2% to 80.0% (856 lines fixed) and `worse` (right before,
wrong after) is 26 lines. (Before the in-app test's fixes of 8 Dec 2026 it was 80.2%, 871 fixed: four memories are now
refused, "bank" at 3am-an, 3d-planning and Green Courier, a generic name, and Green Courier's BBLS to 2301, an account
no row can be coded to. The test's settings carry no bank names, so the client's own bank as a payee is not refused
there.) What the test does not say: `changed_without_memory` is 0 by construction (a line no memory
matches keeps the app's account), so it checks the harness, not the app; a memory's knock-on effects through
matching's other rules (HMRC, unmatched transfers, VAT) are not measured; payees the accountant coded to several
accounts with no words to tell them apart, payees with no counterparty, and HMRC (a memory needs words) make no
memory; one-sided transfers are not protected in the app, so the skipped transfers flatter it a little. Separately,
re-matching all 13 companies offline with no memories changed nothing.

Three first runs changed the rules: a payee memory caught lines that only contained its words ("tide" on every "Tide
Card" line, "angel" on "DEBORAH ANGEL"), so it now matches the line's whole payee name, spaces ignored; a payee that
both charges and pays the client had one coded as the other, so a memory takes its line's direction; and HMRC, paid
for VAT, PAYE and corporation tax alike, can't be remembered without words. 25 of the 26 remaining `worse` lines are
3d-planning's, where the accountant coded the same payees to the director's loan early in the year and to expenses
later: no rule made from the first months can get those right. The last is 2102's Revolut fee refund (money in),
caught by a memory made from Revolut's money-in crypto conversions.

The in-app test (`python -m eval.memory_in_app eval/private/workbooks [slug ...] [--out DIR]`; harness
`eval/memory_in_app.py`, its test `tests/test_memory_in_app.py`) runs the same workbooks through the real app: a
throwaway database per company, the client added as the clients page adds it, and a simulated person who corrects
the first three months through `ledger.change_row` and answers each offer as the page would (Always on the payee when
it can be kept, the first word choice standing in for a person's pick when only words can, Just this line on every
conflict). On 8 Dec 2026 it took the later months from 71.1% to 80.7%, with no knock-on changes, but 293 lines made
worse, 266 of them by two memories a person might not have made: "Bank" at Green Courier and "Revolut" at 2102. The
six gaps it found (G1 to G6 above) are fixed: run again on the eleven smaller companies, 2102 stays at 100.0% (it fell
to 37.5%), and none of them has a line made worse.

## Phasing

1. Client memory: the model, the overlay in matching, the `remembered` issue, the Always / Just this once prompt on
   the row and on account questions, the memory list (change, forget), the change log entries, the chat tool, tests,
   and the learning test on the workbooks.
2. Firm hints: the query, the examples in the coding request, the row panel suggestion.
3. Seeding from last year's working papers.

## Calls made in writing this up (for the user to check)

- A memory sets the account only; VAT treatment is a later addition.
- Firm hints need memories on at least two clients that agree; a hint never sets an account itself.
- The most specific memory wins; transfers both statements show beat memories; `_one_sided_transfers` is brought into
  line so a person's choice wins there too.
- Shops that sell everything can't be remembered without words that narrow the rule.
- Memories apply to open years only.

## Left to the builder

- The exact normalisation and the "words" picked to narrow a rule, within the cases above (Beatty Road's ROOF
  contributions, Avanti's PAY and EXP transfers, 2102's crypto conversions, Longcroft).
- The collection's name and indexes, and whether memories load with the client in `store.whole` or apart.
- The wording on the panels, within the house style of the pages.
- The list of payees that sell everything.
