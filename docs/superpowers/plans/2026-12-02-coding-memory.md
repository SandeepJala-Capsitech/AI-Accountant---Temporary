# Coding memory (phase 1: the client's memory) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A person's account correction on a bank or card line can be kept as the client's memory, which codes every matching line of the client's open years from then on, says so on the line, and can be forgotten.

**Architecture:** A memory is a rule kept on the client's document (`clients.memories`). It reaches matching through `BusinessSettings` (built by `ledger.settings_for`), and `matching.match` applies it as an overlay after statement-proven transfers are paired and before the other recode rules; nothing is written to the row, so forgetting a memory reverts its lines at the next recalculation. The pages offer "Always / Just this once" after an account change, list the client's memories on the Overview, and the chat gets a `remember_coding` tool.

**Tech Stack:** Python 3.11, FastAPI, Pydantic v2, MongoDB (pymongo), pytest; Next.js / React / TypeScript, node test runner (`npm test`).

**Spec:** `docs/superpowers/specs/2026-12-02-coding-memory-design.md`. Phases 2 (firm hints) and 3 (seeding from working papers) get their own plans.

## Global Constraints

- Only a person's word makes a memory: the pages' Always, the chat on the person's "always" / "from now on", or the memory list. Never the AI review, never the model's own judgement.
- Order, first wins: a person's choice on the row (`account_chosen`) › a transfer both statements show › the client's memories, most specific first › the other rules › the model.
- Most specific: payee + words (3) › words only (2) › payee only (1); equal: the newest `made_at` wins.
- A memory never targets one of the client's own banks or cards, Suspense (9998), or an account the business type can't use; a payee that sells everything is refused unless the memory has words.
- Memories apply to bank and card lines (`document_type == "statement"`) of open years only: a row dated on or before the last closed year's end is left alone.
- The overlay writes nothing to the row: `remembered_by` is derived, never saved (not in `rows.INPUTS`).
- Code and messages follow the house style: plain English, British spelling, docstrings that say what and why. Issue codes are snake_case and derived ones are listed in `checks.MATCHING_ISSUES`.
- Exact page words: "Always", "Just this once", "Coded as you said on {d MMM yyyy}: {payee} → {account name}", "Forget this", "Update the memory", "Just this line".
- MongoDB tests run with `LEDGERSYNC_TEST_MONGODB_URI` set (a local throwaway server is fine).

## Review Focus

- A memory whose payee also matches one side of a real transfer between the client's accounts: the transfer stays paired, both banks still agree with their statements (Task 3).
- A line a person coded themselves: never recoded by a memory, even one made later from another line (Task 3).
- Two memories matching one line (a payee rule and a LONGCROFT keyword rule; D SMALLMAN and D SMALLMAN + ROOF): the most specific wins, not the first stored (Task 3).
- A closed year: its rows keep their accounts and its trial balance its figures after a memory is made; reopening applies it (Task 4).
- A row with no counterparty, or a payee that sells everything: the offer says why a payee rule can't be made and offers words instead, never a rule that would catch every Amazon line (Tasks 1 and 5).

---

### Task 1: The memory and how it matches

**Files:**
- Modify: `ledgersync/models.py` (new `Memory`, `MemoryDraft`; `Client.memories`; `BusinessSettings.memories`, `BusinessSettings.closed_until`; `Transaction.remembered_by`)
- Modify: `ledgersync/payees.py` (new `SELLS_EVERYTHING`, `sells_everything(*texts) -> Optional[str]`)
- Create: `ledgersync/memory.py`
- Test: `tests/test_memory.py`

**Interfaces:**
- Produces:
  - `Memory(BaseModel)`: `id: int`, `payee: str = ""` (normalised; "" for a keyword rule), `words: tuple[str, ...] = ()` (lowercase), `direction: Optional[Direction] = None` (None: either), `account_code: str`, `made_by: str`, `made_at: str` (ISO), `how: Literal["correction", "question", "chat", "by_hand", "imported"]`, `from_row: Optional[int] = None`, `forgotten_at: Optional[str] = None`, `replaces: Optional[int] = None`.
  - `MemoryDraft(BaseModel)`: the same less `id`, `made_at`, `forgotten_at`; `payee` given as written (normalised by `memory.payee_key`).
  - `Client.memories: list[Memory] = []`; `BusinessSettings.memories: tuple[Memory, ...] = ()` (only those not forgotten); `BusinessSettings.closed_until: Optional[dt.date] = None`; `Transaction.remembered_by: Optional[int] = None`.
  - `memory.payee_key(text: Optional[str]) -> str`: `payees._words` joined by spaces.
  - `memory.line_tokens(text: Optional[str]) -> tuple[str, ...]`: the text's lowercase runs of letters and digits ("T2 TILING / ref: Longcroft1301" → `("t2", "tiling", "ref", "longcroft1301")`).
  - `memory.choice_words(text: Optional[str]) -> frozenset[str]`: the tokens of three letters or more with no digit (as `extractor._wording`): the words a person can pick to narrow a rule.
  - `memory.matches(m: Memory, tx: Transaction) -> bool`: direction fits; `m.payee` empty, or its words all in `payee_key(tx.counterparty)` or all among `line_tokens(tx.description)`; every word of `m.words` is the start of some token of `line_tokens(tx.description)` (so "longcroft" matches "Longcroft1301" and "LongcroftAppliance", "pay" matches "PAYJUNE").
  - `memory.specificity(m: Memory) -> int`: 3 payee and words, 2 words only, 1 payee only.
  - `memory.pick(memories: Sequence[Memory], tx: Transaction) -> Optional[Memory]`: the matching memory with the highest `(specificity, made_at)`.
  - `memory.check(draft: MemoryDraft, settings: BusinessSettings) -> None`: raises `errors.InvalidInput` with a plain sentence for: no payee and no words; an account not in `accounts.BY_CODE`; Suspense; one of `settings.bank_accounts` or any `accounts.ALL_BANK_CODES`; an owner account the business type can't use (`accounts.owner_codes`); a payee `payees.sells_everything` names and no words.

- [ ] **Step 1: Write the failing tests** in `tests/test_memory.py`:
  - `test_a_payee_memory_matches_the_payee_however_it_is_written`: `Memory(payee=payee_key("TROOLI LTD"), account_code="7502", ...)` matches rows with counterparty "Trooli Ltd" and "TROOLI LIMITED", and a row with no counterparty whose description is "TROOLI LTD / ref: TROOLI-9000528"; not "TROOLIX".
  - `test_words_narrow_a_payee_memory`: payee "d smallman", words ("roof",) matches "D SMALLMAN , FLAT 3 ROOF , FP 09/10/24", not "D SMALLMAN , FLAT 3 , FP 12/02/25".
  - `test_a_keyword_memory_matches_any_payee`: words ("longcroft",) matches "T2 TILING / ref: Longcroft1301", "Amelia Viner / ref: LongcroftAppliance" and "Site Response Services Ltd / ref: Inv460-Longcroft"; not "LONGCOURT LTD".
  - `test_a_word_matches_the_start_of_a_word_in_the_line`: payee "m meloni" with words ("pay",) matches "M MELONI 100000001575508662 PAYJUNE" and "M MELONI 300000001554721588 PAY"; not "M MELONI 500000001689935525 EXP." 
  - `test_the_most_specific_memory_wins_then_the_newest`: payee-only TRAVIS PERKINS → 7800 and words-only LONGCROFT → 2330 both match "TRAVIS PERKINS LONGCROFT": `pick` gives 2330; two payee-only memories for TROOLI, the later `made_at` wins.
  - `test_direction_must_fit`: a memory with `direction=Direction.OUT` doesn't match a line in.
  - `test_what_cant_be_remembered` (parametrised): `check` raises `InvalidInput` for account "9998", "1200" (the client's bank), "1240", no payee and no words, payee "AMAZON UK" with no words; doesn't raise for payee "AMAZON UK" with words ("kindle",).

- [ ] **Step 2: Run them to see them fail**

Run: `.venv/bin/python -m pytest tests/test_memory.py -q`
Expected: FAIL, `ModuleNotFoundError: No module named 'ledgersync.memory'`

- [ ] **Step 3: Implement** the models fields, `payees.SELLS_EVERYTHING` (Amazon, Amazon Marketplace, AMZN, eBay, PayPal, Tesco, Sainsbury's, Asda, Morrisons, Waitrose, Aldi, Lidl, Costco, Argos, Wilko, B&M, Home Bargains, Poundland, Etsy, AliExpress, Temu), `sells_everything`, and `ledgersync/memory.py` with the functions above.

- [ ] **Step 4: Run them to see them pass**

Run: `.venv/bin/python -m pytest tests/test_memory.py tests/test_payees.py -q`
Expected: PASS

- [ ] **Step 5: Commit** `feat: a coding memory and how it matches a line`

### Task 2: Keeping memories on the client

**Files:**
- Modify: `ledgersync/store_mongo.py` (`_client` reads `doc["memories"]`; new `add_memory`, `forget_memory`)
- Modify: `ledgersync/ledger.py:30-41` (`settings_for` passes `memories` not forgotten and `closed_until`)
- Test: `tests/test_store_mongo.py`, `tests/test_ledger.py`

**Interfaces:**
- Consumes: `Memory`, `MemoryDraft`, `memory.payee_key` (Task 1).
- Produces:
  - `MongoStore.add_memory(client_id: int, draft: MemoryDraft) -> Memory`: id from `self._next_id("memory")`, `made_at` now, payee normalised by `payee_key`, words lowercased; `$push` to `memories`, `$inc revision`; `NotFound` for an unknown client. When `draft.replaces` is set, that memory's `forgotten_at` is set in the same update.
  - `MongoStore.forget_memory(client_id: int, memory_id: int) -> Memory`: sets `forgotten_at`; `NotFound` for an unknown memory or one already forgotten.
  - `ledger.settings_for(client)`: `memories=tuple(m for m in client.memories if m.forgotten_at is None)`, `closed_until=client.closed_years[-1].end if client.closed_years else None`.

- [ ] **Step 1: Write the failing tests**: `test_a_memory_is_kept_with_the_client_and_forgotten_on_request` (add two, `get_client(...).memories` has both in order with ids, forget one: `forgotten_at` set, still listed); `test_a_memory_that_replaces_another_forgets_it`; `test_settings_carry_the_memories_not_forgotten_and_the_last_closed_year_end` (in `tests/test_ledger.py`).
- [ ] **Step 2: Run them to see them fail**: `LEDGERSYNC_TEST_MONGODB_URI=mongodb://127.0.0.1:27017 .venv/bin/python -m pytest tests/test_store_mongo.py tests/test_ledger.py -q -k memor` — FAIL, `AttributeError: 'MongoStore' object has no attribute 'add_memory'`.
- [ ] **Step 3: Implement** the two store methods, `_client`'s reading, and `settings_for`.
- [ ] **Step 4: Run them to see them pass** (same command): PASS.
- [ ] **Step 5: Commit** `feat: memories kept on the client and carried in its settings`

### Task 3: The overlay in matching

**Files:**
- Modify: `ledgersync/matching.py` (`match`: reorder so `_pair_transfers` runs before `_hmrc_references`, `_hmrc_accounts`, `_no_vat_unregistered`, `_shares_unconfirmed`; new `_remembered`; `_pair_transfers` no longer calls `_unmatched_transfers`, `match` calls it after the memories; `_one_sided_transfers` skips `account_chosen` lines)
- Modify: `ledgersync/checks.py` (`"remembered"` in `MATCHING_ISSUES`)
- Test: `tests/test_matching.py`

**Interfaces:**
- Consumes: `memory.pick` (Task 1); `BusinessSettings.memories`, `closed_until` (Task 2).
- Produces: `_remembered(rows: list[Transaction], settings: BusinessSettings, paired: set[int]) -> list[Transaction]`: each statement line not in `paired`, not `account_chosen`, dated after `settings.closed_until`, that `pick` finds a memory for and whose account differs: recoded to the memory's account, normalised again, `account_chosen=True`, `remembered_by=memory.id`, with an info issue `remembered`: "Coded as you said on {made_at as d MMM yyyy}: {payee or the words} → {account name}." A line already on the memory's account gets `remembered_by` and the issue too, so the pages and counts see it.

- [ ] **Step 1: Write the failing tests** (in `tests/test_matching.py`, using `helper_row`, `normalise_and_match`, `only_issue`, `trial_balance`, `TWO_BANKS`, `BANK_AND_CARD`):
  - `test_a_memory_codes_a_line_the_model_coded_otherwise`: TROOLI line on 7501 with a TROOLI → 7502 memory in the settings: account 7502, `remembered_by` the memory's id, `only_issue(..., "remembered").severity == "info"`, and the message names "Telephone and Internet".
  - `test_a_memory_leaves_a_line_a_person_coded`: the same line with `account_chosen=True` stays 7501.
  - `test_a_memory_doesnt_pull_a_real_transfer_out_of_its_pair`: the `_card_payoff()` pair on BANK_AND_CARD plus a keyword memory, words ("payment", "received") → 2330 (as an Always on a sister company's repayment would make): the pair still pairs (`recorded_by` set) and 1200 and 1240 are as without the memory; a third card line "Payment received - thank you" with no bank side goes to 2330.
  - `test_the_most_specific_memory_codes_the_line`: payee TRAVIS PERKINS → 7800 and words LONGCROFT → 2330; "TRAVIS PERKINS LONGCROFT" goes to 2330, "TRAVIS PERKINS" to 7800.
  - `test_a_memory_beats_the_hmrc_and_shares_rules`: ABDULLAH M "START UP" line coded 3000 with an ABDULLAH M → 2300 memory: 2300, no `shares_unconfirmed`; HMRC Shipley line coded 2202 with an HMRC SHIPLEY → 2320 memory: 2320, no `hmrc_which_tax`.
  - `test_a_memory_replaces_the_question_an_unmatched_transfer_raises`: card line "PAYMENT RECEIVED" coded 1200 with no bank side (BANK_AND_CARD, a 1200 line out elsewhere) and a memory → 2330: 2330, no `transfer_unmatched`.
  - `test_a_line_in_a_closed_year_isnt_remembered`: `closed_until` 31 Mar 2025, a line dated 10 Mar 2025 keeps its account.
  - `test_a_one_sided_transfer_leaves_a_line_a_person_coded`: `_card_payoff()` with the bank side `account_chosen=True` on 7501 stays 7501 (today it is recoded).
- [ ] **Step 2: Run them to see them fail**: `.venv/bin/python -m pytest tests/test_matching.py -q -k "memory or remembered or one_sided_transfer_leaves"` — FAIL.
- [ ] **Step 3: Implement** `_remembered`, the reorder, and the `account_chosen` check in `_one_sided_transfers`.
- [ ] **Step 4: Run the whole matching file and the files the reorder can touch**: `LEDGERSYNC_TEST_MONGODB_URI=... .venv/bin/python -m pytest tests/test_matching.py tests/test_books.py tests/test_adapter.py tests/test_evidence_rules.py -q` — PASS.
- [ ] **Step 5: Commit** `feat: the client's memories code its lines, after real transfers and before the other rules`

### Task 4: In the books

**Files:**
- Modify: `ledgersync/books.py` (nothing new if `_Books.settings` uses `settings_for`, which Task 2 changed; add only what the tests show is missing)
- Test: `tests/test_books.py`

**Interfaces:**
- Consumes: Tasks 2 and 3.

- [ ] **Step 1: Write the failing tests** (`mongo_store`, `acme_with_year_one`, `add_rows`, `net`):
  - `test_a_memory_recodes_the_years_lines_and_forgetting_it_puts_them_back`: three TROOLI statement lines on 7501; `add_memory` TROOLI → 7502: `trial_balance` has 7502 at their total and 7501 nil; `forget_memory`: back to 7501.
  - `test_a_closed_year_keeps_its_figures_when_a_memory_is_made`: two years, the first closed with a TROOLI line on 7501; memory made: the closed year's trial balance and its ledger rows unchanged, the open year's line on 7502; `books.reopen` the first year: its line on 7502.
  - `test_forgetting_a_memory_asks_again_what_the_line_asks`: an "account unclear" line (9998, `account_unclear`) coded by a memory to 7504 has no `account_unclear` warning; forgotten, it has it again.
- [ ] **Step 2: Run them**: `LEDGERSYNC_TEST_MONGODB_URI=... .venv/bin/python -m pytest tests/test_books.py -q -k memory` — expect FAIL only if a gap exists; if all pass at once, the tests still stay (they pin Task 2 and 3 together) and note in the commit that no code changed.
- [ ] **Step 3: Fix what fails** (likely the closed-year ledger view, `books._saved_rows`, which must match with the year's settings carrying `closed_until`).
- [ ] **Step 4: Run them**: PASS.
- [ ] **Step 5: Commit** `test: memories in the books, closed years untouched`

### Task 5: The API

**Files:**
- Modify: `ledgersync/models.py` (`ChangeKind` gains `"memory_made"`, `"memory_forgotten"`; new `MemoryView`, `RememberOffer`)
- Create: `ledgersync/remembering.py` (the offer and the view, so `server.py` stays thin)
- Modify: `server.py` (four routes)
- Test: `tests/test_memory_api.py`

**Interfaces:**
- Consumes: Tasks 1–4; `server.changed(client_id, kind, summary, row_ids=..., before=..., after=..., year_start=...)`.
- Produces:
  - `MemoryView(Memory)`: plus `account_name: str`, `lines: int` (rows of the year with `remembered_by == id`), `overlaps: list[int]` (ids of other active memories that match a line this one codes), `overridden: int` (the year's lines it matches that a person coded to another account; the list marks it "often overridden" from 2).
  - `RememberOffer(BaseModel)`: `payee: str` (as written on the row; "" when none), `account_code: str`, `account_name: str`, `words_choices: list[list[str]]` (words that tell the payee's lines of another kind apart, e.g. `[["roof"]]`; empty when its lines read alike), `lines: int` (the client's other open-year statement lines, not `account_chosen`, the memory would recode), `overlaps: list[MemoryView]`, `refused: Optional[str]` (why no payee rule can be made: no counterparty, sells everything; the page then offers only words), `current: Optional[MemoryView]` (the memory that codes this row now, for "Update the memory / Just this line").
  - `remembering.offer(store, client_id: int, row_id: int, account_code: str, words: tuple[str, ...] = ()) -> RememberOffer`
  - `remembering.views(store, client_id: int, year_start: dt.date) -> list[MemoryView]` (active first, then forgotten)
  - Routes:
    - `GET /api/clients/{client_id}/rows/{row_id}/remember?account_code=7502&words=roof` → `RememberOffer`
    - `GET /api/clients/{client_id}/years/{start}/memories` → `list[MemoryView]`
    - `POST /api/clients/{client_id}/memories` (body `MemoryDraft`, `X-LedgerSync` header required) → `Memory`; `memory.check` then `store.add_memory`; `changed(client_id, "memory_made", "Remembered: {payee or words} → {account name}", row_ids=[from_row] if any)`.
    - `DELETE /api/clients/{client_id}/memories/{memory_id}` (`X-LedgerSync`) → `Memory`; `changed(client_id, "memory_forgotten", "Forgot: …")`.

- [ ] **Step 1: Write the failing tests** (pattern of `tests/test_clients_api.py`: the `api` fixture, `add`, `manual`):
  - `test_the_offer_counts_the_lines_a_memory_would_recode`: five TROOLI lines on 7501, one of them `account_chosen` on 7504: the offer for row 1 → 7502 has `lines == 3` (not itself, not the chosen one), `refused is None`.
  - `test_the_offer_refuses_a_payee_rule_for_a_shop_that_sells_everything`: an AMAZON line: `refused` says so; with `words=kindle`, `refused is None`.
  - `test_the_offer_offers_the_words_that_tell_a_payees_lines_apart`: D SMALLMAN lines, two mentioning ROOF: `words_choices == [["roof"]]`.
  - `test_making_and_forgetting_a_memory_changes_the_books_and_the_log`: POST → 201-ish 200 with the memory; the ledger's rows recoded with `remembered_by`; `GET .../memories` lists it with `lines`; the change log has `memory_made` then, after DELETE, `memory_forgotten`; the rows back as read.
  - `test_a_memory_for_the_clients_own_bank_is_refused`: POST with `account_code` "1200" → 422, `detail.code == "invalid_input"`.
  - `test_the_offer_for_a_remembered_row_names_its_memory`: `current.id` is the memory's.
  - `test_a_memory_people_keep_overriding_says_so`: a TROOLI → 7502 memory and two TROOLI lines a person coded to 7504: its view has `overridden == 2`.
- [ ] **Step 2: Run them to see them fail**: `LEDGERSYNC_TEST_MONGODB_URI=... .venv/bin/python -m pytest tests/test_memory_api.py -q` — FAIL (404).
- [ ] **Step 3: Implement** `remembering.py`, the models, the routes. `words_choices`: among the payee's open-year lines, words in some lines' `choice_words` and not in all of them, excluding the payee's own words; at most three choices, the most frequent first.
- [ ] **Step 4: Run them, and `tests/test_reviews.py tests/test_upkeep_api.py`** (the new change kinds reach the upkeep and the review): PASS.
- [ ] **Step 5: Commit** `feat: remember a coding, list and forget memories, through the API`

### Task 6: The pages

**Files:**
- Modify: `frontend/src/lib/clients.ts` (types `Memory`, `MemoryView`, `RememberOffer`; `rememberOffer`, `listMemories`, `makeMemory`, `forgetMemory`)
- Create: `frontend/src/lib/remember.ts` (pure helpers), `frontend/src/lib/remember.test.ts`
- Create: `frontend/src/components/RememberPrompt.tsx`, `frontend/src/components/MemoryList.tsx`
- Modify: `frontend/src/components/useRowDialogs.tsx:29` (after `changeRow` resolves with `account_code` in the change on a statement row, show `RememberPrompt`), `frontend/src/components/IssueList.tsx` (the same after an issue fix that sets `account_code`, which is how account questions are answered; "Forget this" on a `remembered` issue), `frontend/src/components/OverviewSection.tsx` (`MemoryList`), `frontend/src/lib/ledger.ts` (title `remembered: 'Coded from memory'`)

**Interfaces:**
- Consumes: the Task 5 routes.
- Produces (`remember.ts`):
  - `promptText(offer: RememberOffer, client: string): string` → "Always code TROOLI LTD lines to Telephone and Internet for Avanti?"; with words: "Always code D SMALLMAN lines mentioning roof to …"; keyword only: "Always code lines mentioning longcroft to …".
  - `linesText(n: number): string` → "" for 0, "and 1 other line" / "and 11 other lines".
  - `contradictionText(current: MemoryView, account: string): string` → "This line is coded from memory (TROOLI LTD → Telephone and Internet). Update the memory to Office Stationery, or just this line?"
  - `draftFrom(offer: RememberOffer, rowId: number, how: 'correction' | 'question', words: string[]): MemoryDraft`

- [ ] **Step 1: Write the failing tests** in `remember.test.ts` for the four helpers with the exact strings above (and singular/plural, keyword-only, words joined with " and ").
- [ ] **Step 2: Run them to see them fail**: `cd frontend && npm test` — FAIL (module not found).
- [ ] **Step 3: Implement** the helpers, the API functions, the list's heading "Coding memory: {n} memories, coding {lines} lines this year", `RememberPrompt` (one line under the row: the text, `linesText`, a choice of the offered words when `words_choices` isn't empty, buttons "Always" and "Just this once"; when `offer.current` is set and differs, "Update the memory" and "Just this line", where Update sends `replaces: current.id`; when `offer.refused`, the reason and, if words are offered, only the words rule), `MemoryList` (table: what it matches, account, made by and when, lines, Forget; overlapping and forgotten ones marked), the hooks in `useRowDialogs` and `IssueList`, the title.
- [ ] **Step 4: Run** `cd frontend && npm test && npx tsc --noEmit` — PASS; then check it in the preview app (`.claude/launch.json` `api-site-preview-8092` + `web-site-preview-3005`): change a TROOLI line's account, see the prompt with the count, press Always, see the other lines recoded with "Coded as you said on …", forget it from the Overview, see them go back. Screenshot the prompt and the list for the review.
- [ ] **Step 5: Commit** `feat: Always / Just this once after an account change, the client's memory list`

### Task 7: The chat

**Files:**
- Modify: `ledgersync/agent/tools.py` (new tool `remember_coding`), `ledgersync/agent/prompt.py` (when to use it)
- Test: `tests/test_agent.py`

**Interfaces:**
- Consumes: `remembering.offer`, `memory.check`, `store.add_memory`, the change log (Task 5).
- Produces: tool `remember_coding(row_id: int, account_code: str, words: list[str] = [], reason: str) -> dict` (the memory made, or the refusal in words); `how="chat"`, `made_by` the person in the chat context.

- [ ] **Step 1: Write the failing tests** (`ScriptedChatModel`, `call`, `say`, `build_agent`): `test_the_agent_remembers_a_coding_the_person_says_to_always_use` (a scripted `call("remember_coding", row_id=…, account_code="7502", reason="The person said always")`: the client has the memory, `how == "chat"`, the change log has `memory_made`); `test_remember_coding_refuses_what_cant_be_remembered` (account "9998": the tool answers with the refusal, no memory); `test_the_prompt_says_to_remember_only_on_the_persons_word` (the prompt text holds "only when the person says" and "remember_coding").
- [ ] **Step 2: Run them to see them fail**: `LEDGERSYNC_TEST_MONGODB_URI=... .venv/bin/python -m pytest tests/test_agent.py -q -k remember` — FAIL.
- [ ] **Step 3: Implement** the tool and two prompt lines: use it only when the person says "always", "every time", "from now on" or answers the pages' Always in words; never on your own judgement; say what it will recode.
- [ ] **Step 4: Run** `tests/test_agent.py tests/test_specialists.py`: PASS.
- [ ] **Step 5: Commit** `feat: the chat remembers a coding on the person's word`

### Task 8: The learning test on the workbooks

**Files:**
- Create: `eval/memory_learning.py`
- Test: `tests/test_memory_learning.py`
- Data (not committed): `eval/private/workbooks/<company>/` (the extracted cases: `client.json`, `key_lines.csv`) and a final run's ledger snapshots (`<run>/<company>/after/ledger.json`), copied from the 1–2 Dec working files.

**Interfaces:**
- Consumes: `memory.payee_key`, `memory.choice_words`, `memory.pick`, `MemoryDraft`/`Memory`.
- Produces: `learn(key_lines: list[dict], rows: list[dict], first_months: int = 3) -> Report` where `Report` holds per company `before` and `after` same-account rates on the later months, `changed_without_memory` (must be 0) and `memories` made. Memories: for each payee (the app row's counterparty) in the first months whose accountant account differs from the app's, one payee memory to the accountant's account; when that payee's accountant accounts differ by wording, payee + words memories instead. `python -m eval.memory_learning <cases dir> <runs dir>` prints a table.

- [ ] **Step 1: Write the failing tests** on a five-line fixture built in the test: TROOLI coded 7501 by the app and 7502 by the accountant in month 1 and month 5: `after` rate for month 5 is 100% and `before` 0%; a payee seen only in month 5 is unchanged; `changed_without_memory == 0`.
- [ ] **Step 2: Run them to see them fail**: `.venv/bin/python -m pytest tests/test_memory_learning.py -q` — FAIL.
- [ ] **Step 3: Implement** `eval/memory_learning.py`.
- [ ] **Step 4: Run it on the real workbooks**: `.venv/bin/python -m eval.memory_learning eval/private/workbooks <final runs dir>`; expected: `after` ≥ `before` for every company and `changed_without_memory == 0`; paste the table into the spec's "Measuring it" section.
- [ ] **Step 5: Commit** `test: the learning test on the accountants' workbooks`

### Task 9: The whole suite and the handoff

- [ ] **Step 1:** `LEDGERSYNC_TEST_MONGODB_URI=... .venv/bin/python -m pytest -q` — all pass but the three `test_agent_eval` run-case tests that fail on the last commit before this work (if those still fail the same way, say so; if any other fails, fix it).
- [ ] **Step 2:** `cd frontend && npm test && npx tsc --noEmit` — PASS.
- [ ] **Step 3:** Add a "Coding memory" paragraph to `README.md` under "What the rules book on sight", and an entry in `HANDOFF.md` (what was built, what is left: phases 2 and 3).
- [ ] **Step 4: Commit** `docs: coding memory`
