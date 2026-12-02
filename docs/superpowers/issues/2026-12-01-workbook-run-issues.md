# Issues from the accountants' workbooks run of 1 Dec 2026

Sixteen accountants' year-end workbooks (14 distinct: MINT (1), (2), (3) are one file; E8 Studios holds only a trial
balance, so it can't be run). Each company's bank and card statements were put through the app as the bank exports
them, with the accountant's own coding columns taken out, on a throwaway copy of the app (its own MongoDB database,
the runner's relay recording every model call). The app's books were then scored against the accountant's: each bank
line's account, and the trial balance (opening balances plus the accountant's coding of the same bank lines, and the
accountant's final trial balance with the year-end journals the app doesn't make).

Working files (not in git): the scratchpad's `cases/<company>/` (statements, the accountant's coding, opening
balances, final TB, notes) and `runs/` (`r1-*` before the fixes, `r2-*` after). Scripts: `scripts/run_cases.py`
(drive the app), `scripts/compare.py` (score), `scripts/build_report.py` (the results workbook).

## App errors found and fixed

Each: what was seen, the root cause, the fix (test first), status. None is committed yet.

| # | What was seen | Root cause | Fix |
|---|---|---|---|
| W1 | Green Courier's RBS statement (3,538 lines) failed after 22 minutes: every line lost | One coding request (50 lines) got an empty answer from the model; `extractor.code_statement` let the error end the whole read | A batch whose answer is unusable is asked again once; if it fails again its lines go on Suspense with one warning and the rest of the file is kept. A model that can't be reached still fails the read |
| W2 | 3D Planning's American Express card (1,016 lines, paid in / paid out / amount owed) failed: "The AI model returned an empty answer" | `tables.statement` refused it because the balance rises with spending, against the columns' directions; the whole file then went to the model in one request (46k tokens) | On a card, a balance that grows with what is paid out is what is owed, not a contradiction: read in code. It now opens at £6,489.65 and closes at £14,730.94, as the accountant's TB has it |
| W3 | £356k of costs across 11 companies sat in Suspense: every bank line of £50 or more with no receipt (over £250, no full VAT invoice) | The document rules held a cost out of the profit and loss until its paper came | The user's ruling: booked to its account with no VAT reclaimed, the document still asked for (`document_wanted`, and the question). The same for a receipt over £250 that isn't a full VAT invoice. VAT is reclaimed once the document comes. One exception, found by the test suite: a bank line that may pay a document already in the books (matching lists it as a candidate: an undated invoice, another payee's invoice of the same amount) stays held until it is linked, or the cost would be counted twice. The Debtors or Creditors brought forward without their invoices is not such a document: matching offers it to every payment, and in the final run it held two of 2102 Commodities' lines and five of Green Courier's until that was excluded |
| W4 | JEN C Events, Beatty Road and Avanti (none VAT registered) had lines waiting for "a full VAT invoice" | The rule ignored the client's VAT registration (its settings were accepted, unused) | A client that isn't VAT registered is only ever asked for a receipt or invoice |
| W5 | £54k of 3D Planning's Houzz Pro payouts and JEN C's Stripe payouts were missing from turnover | A payout with no payout report sat in 1250 Payment Processor Clearing | The user's ruling: booked to Sales as received, the payout report asked for; once it comes, the payout clears 1250 and the report books the sales, fees and refunds (no double count) |
| W6 | Avanti's Amazon refunds went to Payment Processor Clearing (and would have become sales under W5) | Amazon is on the processor list, so any money in from Amazon was read as a seller's payout | Money back from a marketplace for exactly what was bought there in the two weeks before is a refund: it cancels the purchase (`_reversals`) |
| W7 | DEBITAM, the firm's own fee, was coded Petty Cash (Avanti £3,058.80, Beatty £360, both silently), Staff Welfare (Pitch Direct) and Purchases (Lumiadd) | The model can't know the firm's collection name | New firm setting `LEDGERSYNC_FIRM_FEE_NAMES` (here `DEBITAM`): a bank line naming one is Accountancy Fees |
| W8 | A payment to a named payee was booked to Petty Cash | Nothing checked that Petty Cash is cash | A bank line coded to Petty Cash that isn't a cash withdrawal (cash, ATM, cashpoint, withdrawal, LNK) goes to Suspense, account unclear |
| W9 | 4 Green 1 Red's savings account £137,000 above its statement, its investment account £131,967 below nil | Both sides of the transfers were on the client's statements, each coded to the wrong one of its accounts (savings "Funds deposited" to the investment account; "Tide Investments" lines to savings), so they never paired and the money moved twice | Two lines on two of the client's statements, the same amount the opposite ways within three days, both coded to one of its accounts: paired, each recoded to the other's account (pairs one side already names first). A person's own choice stays |
| W10 | 3D Planning's Tide 5333 £49,367 below its statement | Card repayments made by the sister companies were coded as paid from Tide 5333, whose statement shows no such payment | A line coded to another of the client's accounts whose statements are in, which none of them pairs with, goes to Suspense with a question ("who paid it?"). If that account's statements aren't in at all, or show no money moving the other way at all (Green Courier's card sheet lists only its spending, no repayments), it stays a transfer: such a statement can't say the money didn't arrive. A person's "book it without its document" also applies to a line held because it may pay a document |
| W11 | 3AM-AN's £21,560.69 corporation tax to HMRC Shipley booked as VAT (and, in the re-run, as PAYE); Avanti's "HMRC - ACCOUNTS OFFICE" PAYE booked as corporation tax | The model guessed the tax, differently each run | HMRC Shipley and Cumbernauld take no VAT (VAT goes to "HMRC VAT"); the Accounts Office is PAYE. A payment there read as any of HMRC's taxes pays the corporation tax or PAYE owed at the start of the first year when it is within £50 or 1% of it and only one fits (the opening balances now reach matching); read as VAT and fitting neither, it is held in Suspense and asked about |
| W12 | 2102 Commodities (not VAT registered): £400 "To Tax" booked to VAT Liability | Nothing stopped a VAT account for an unregistered client | A bank line on a VAT account dated when the client isn't registered goes to Suspense, to be recoded |
| W13 | 4 Green 1 Red: £131,659 from "ABDULLAH M / ref: START UP" booked as share capital (the client says it is a loan) | The model read "start up" money as shares; a bank line can't show an allotment | Money in read as shares issued is held in Suspense and asked about ("shares, or a loan?"); a person's own choice stays |
| W14 | One payee coded several ways in one statement: Trooli broadband as Postage, Software, Subsistence and Suspense; Trustatrader as Investments, Software, Loans and Suspense; NEST pension as Software; a golf club as Vehicle Repairs | Each batch of 50 lines is coded on its own, knowing nothing of the others | After the statement is coded, a payee two thirds or more of whose lines agree has the rest take that account, with no model call; any other payee whose lines got different accounts is shown to the model again with all its lines together and how each was first coded (one request per 50 lines, at medium thinking), told to keep the majority when it fits; an unusable answer keeps the first coding. (The first version re-asked every mixed payee, and moved Beatty Road's leaseholders' service charges, mostly coded Sales, all to Rent Income: the re-run caught it. And a payee's lines are taken as one kind only when they are worded alike, references aside: Revolut is the payee of 2102 Commodities' monthly fees and of its crypto conversions, and the fees' majority had put the conversions on Bank Charges) |
| W15 | In the final run, 3D Planning's Amex card, Avanti's statement and three of Green Courier's statements each failed whole, after up to two hours of coding: "OpenRouter sent nothing for 200 seconds" | A stalled answer (ModelTimeout) wasn't covered by W1, which caught only unusable ones, so one stall threw away every line coded before it | A stalled batch is asked again once; if it stalls again its lines go on Suspense with a warning and the rest is kept. Once three batches in a row have gone unanswered, the lines left go on Suspense with one warning without asking (so a provider that has stopped costs minutes, not hours), and what was coded is kept. The payees' second look (W14) keeps the first coding if it stalls |
| W16 | Found on the first complete Green Courier run (2 Dec): £1,359,088.92 of its invoice-finance account's advances to its current account in Suspense, 181 lines | Each advance names the current account's number ("->504110/40332209/GBP/C 28202875"; the client calls 1200 "NatWest current 40332209"), but the model coded 121 of them to the reserve account and 60 to the other current account, and the current account's side ("RBS INVOICE FINANC") to Loans. No rule pairs a line coded to the wrong one of the client's accounts with one coded to an account that is none of them, so W10 held all 181 | The client's settings carry the account numbers its bank accounts' names hold (runs of six digits or more). Before transfers are paired, a bank or card line that names exactly one of them, not its own, is recoded to that account with a note, and the pairing then finds the other side (recoding the current account's line from Loans). Whole numbers only (a card number doesn't name an account); a person's choice, and a line naming its own account or two of them, stay as they are. The number is the money's own record of where it went, so it comes before the memories. Re-matched: 183 advances paired (two the reader had left unclear among them), £1,371,035.14 out of Suspense and Loans |
| W17 | Found on the same run: Green Courier's 12 repayments of its NatWest OneCard from the current account, £65,353.11, in Suspense | The card's sheet lists no repayment, but 20 refunds from shops. W10 keeps a line a transfer only when the other account's statement shows no money moving the other way at all, and the refunds counted | For a payment to one of the client's cards, what counts is a repayment coming in on the card's statement: a line in on the card coded to another of the client's accounts, or worded as a card payment. Refunds don't count. When the card's statement shows no repayment, the payment stays a transfer only when it names the card: its words hold every word of the card's name, the client's, but those any card's name may hold (credit, card, account, business, company, the) and numbers. So "NATWEST ONECARD 5569510000000000" names "NatWest OneCard credit card", and 11 Amex merchant-fee direct debits (£98.02) the model had also coded to the OneCard ("AMERICAN EXPRESS P PA43686426") don't, and are still held and asked about. A card named only "Credit card" keeps none. A card with no statement in the books, and every other account, are as W10 has them; 3D Planning's Amex, whose statement shows its repayments, still holds the sister companies'. Re-matched: the 12 repayments booked to the card, the 11 fees still in Suspense |

Agent prompt updated for W3 and W5 (`ledgersync/agent/prompt.py`), and the pages name the five new issues.

## Not app errors (left as they are)

- **What the accountant knew from the client.** 3D Planning's Amex card carries all three sister companies' spending
  (829 lines); the accountant tagged each line by company, a column that is theirs, not the bank's. 4 Green 1 Red's
  Longcroft project costs where the line doesn't name Longcroft SPV 1 Ltd; Avanti's suspense items; the director's
  account items the client explained in the query sheets.
- **Judgement calls**, where the app's account is as defensible as the accountant's: a second director's own loan
  account (2251) where the accountant keeps one; rent from a letting agent as Sales (Mint); leaseholders' roof
  contributions as income (Beatty Road; the accountant used the director's account); monthly "PAY" transfers to the
  director as directors' salaries (Avanti); "Wages and divs" as dividends (3D Planning); hire purchase as a loan;
  Google Ireland as advertising; Intuit and Xero as software; surveyors as professional fees; asset or expense for
  equipment bought; Startrader as an investment; Beatty Road's leaseholders' service charges as Rent Income in some runs
  and Sales in others (the same profit; the workbook doesn't say what the company does); which of HMRC's taxes a small
  payment to HMRC Shipley or a direct debit "HMRC SDDS" is, with no reference and no balance owed that it fits.
- **Kept asking (the user's ruling).** Amazon and similar shops whose bank line doesn't say what was bought stay
  "account unclear" and asked about.
- **The AI review** runs only on the issues it has an action for (dates, duplicates, conflicts, VAT), so books built
  from statements alone mostly give it nothing to do; where it ran it changed nothing and asked one sensible question
  (3D Planning's 89 Amex lines dated before the year).

## Results: first run against the final run

Final run on 2 Dec 2026, every fix above in, no read hurt by the network (the scorer now flags a read with batches left
uncoded; the overnight runs of 3D Planning and Green Courier that the network stalled were run again). "Same" is the
account the app coded each bank line to against the accountant's; "same or group" counts an account that changes no
total in the filed accounts. "Accountant" profit is the opening balances plus the accountant's own coding of the same
bank lines, so the year-end journals the app doesn't make (accruals, depreciation, payroll, corporation tax) are left
out of both. Lines the accountant left in Suspense are not scored.

| Company | Bank lines | Same | Same or group | Held for paperwork | Accountant profit | App profit, first → final |
|---|---|---|---|---|---|---|
| 2102 Commodities | 47 | 85% → 85% | 85% → 85% | £0 → £0 | −£115 | −£115 → −£115 |
| Mint 2025-26 | 105 | 75% → 76% | 75% → 76% | £1,687 → £0 | £12,737 | £15,124 → £12,767 |
| Pitch Direct | 64 | 75% → 77% | 83% → 84% | £885 → £0 | −£1,691 | −£746 → −£1,607 |
| Mint 2024-25 | 57 | 67% → 67% | 67% → 67% | £887 → £0 | £7,816 | £8,704 → £7,861 |
| Lumiadd | 290 | 66% → 72% | 70% → 77% | £20,565 → £0 | −£6,140 | £7,670 → −£4,126 |
| 4 Green 1 Red | 379 | 66% → 69% | 67% → 70% | £139,347 → £0 | −£40,282 | £20,980 → −£55,279 |
| 3AM-AN | 338 | 50% → 52% | 58% → 64% | £53,187 → £0 | £141,620 | £168,191 → £128,436 |
| JEN C Events | 77 | 31% → 48% | 60% → 68% | £31,750 → £0 | −£27,843 | £2,148 → −£27,836 |
| Avanti CIC | 488 | 41% → 44% | 43% → 45% | £31,222 → £0 | £31,295 | £78,582 → £24,357 |
| Beatty Road 2026 | 55 | 22% → 26% | 24% → 27% | £2,125 → £0 | −£400 | £1,695 → −£40 |
| Beatty Road 2025 | 74 | 66% → 27% | 68% → 28% | £13,146 → £0 | −£11,703 | £13,944 → £438 |
| 3D Planning | 1,426 | 20% → 25% | 21% → 28% | £63,648 → £0 | £46,863 | £17,663 → £7,337 |

- Beatty Road 2025's fall is one judgement, not an error: the model put the leaseholders' service charges on Rent
  Income in the final run (Sales in the first), the same profit under another income heading.
- 3D Planning's low figures are its 829 Amex lines that are the sister companies' spending (the accountant's own tags);
  on Maidstone's own 597 lines the app agrees 60% (66% same or group), against 47% (51%) in the first run.
- 4 Green 1 Red's larger loss is the Longcroft project costs the accountant knew were the related company's, and VAT
  the accountant reclaimed without invoices. Every one of its bank accounts now agrees with its statement.
- Green Courier was first run to completion on 2 Dec 2026: 7,803 bank lines. The review stage didn't run, because the
  model provider's credits ran out. W16 and W17 were found on it. Its figures: _to be filled in_.
- Tests: the whole suite passes (2,170) but for three `test_agent_eval` run-case tests that fail the same way on the
  last commit, before these changes; `npm test` (240) and `tsc` pass.

## Still open

| # | What | Why it isn't fixed | What would fix it |
|---|---|---|---|
| O1 | The model doesn't know what some UK businesses are: Trooli (broadband) coded Postage or Software, Trustatrader (a directory listing) Software or unclear, NEST (pension) Software, Birchwood Park (a golf club) Travel | Not a booking rule: what the payee is. W14 makes a payee's lines agree within one statement, so a wrong account is now at least applied consistently, but it can't make it right, and it doesn't look across a client's statements (Trooli went to Postage on one Tide account and Software on the other) | A list of known UK payees and their accounts (pension providers, broadband and phone companies, directories), the coding asked at more thinking than "low", and the consistency pass run over all of a client's statements in the books rather than one file. A choice for the user |
| O2 | Three `test_agent_eval` run-case tests fail | They fail the same way on the last commit, before these changes | Not looked into |
