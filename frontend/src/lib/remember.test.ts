// Run with: npm test (Node's own test runner; Node strips the TypeScript types itself).
import { test } from 'node:test'
import assert from 'node:assert/strict'
import type { MemoryPreview, MemoryView, RememberOffer } from './clients.ts'
import {
  accountToRemember, canKeep, contradictionText, directionText, draftFrom, forgetQuestion, handDraft, askingAfter, linesChoices,
  linesText, madeText, memoryHeading, memoryMarks, overlapText, previewQuery, previewText, promptText, rememberedText,
  forgetFromLineQuestion, forgottenText, handPayee, offersForget, overriddenOften, reachText, updateDraft, updatedText,
} from './remember.ts'

const offer = (change: Partial<RememberOffer> = {}): RememberOffer => ({
  payee: 'TROOLI LTD', account_code: '7502', account_name: 'Telephone and Internet', words_choices: [], lines: 4,
  from_accounts: [{ code: '7501', name: 'Postage', lines: 4 }], overlaps: [], refused: null, current: null,
  direction: 'out', ...change,
})

const view = (change: Partial<MemoryView> = {}): MemoryView => ({
  id: 3, payee: 'trooli', words: [], direction: null, account_code: '7502', made_by: 'user', how: 'correction',
  from_row: 12, replaces: null, made_at: '2026-11-12T10:30:00+00:00', forgotten_at: null,
  description: 'TROOLI LTD', account_name: 'Telephone and Internet', lines: 5, overlaps: [], overridden: 0, ...change,
})

test('the prompt asks to always code the payee’s payments, or money from it, as the account, for the client', () => {
  assert.equal(promptText(offer(), 'Avanti'), 'Always code payments to TROOLI LTD as Telephone and Internet for Avanti?')
  assert.equal(promptText(offer({ direction: 'in' }), 'Avanti'),
               'Always code money from TROOLI LTD as Telephone and Internet for Avanti?')
  assert.equal(promptText(offer({ direction: null }), 'Avanti'),
               'Always code TROOLI LTD lines as Telephone and Internet for Avanti?')
})

test('a narrower rule names the words its lines mention, joined with "and"', () => {
  const smallman = offer({ payee: 'D SMALLMAN', account_name: "Director's Loan Account" })
  assert.equal(promptText(smallman, 'Beatty Road', ['roof']),
               "Always code payments to D SMALLMAN mentioning roof as Director's Loan Account for Beatty Road?")
  assert.equal(promptText(smallman, 'Beatty Road', ['flat', 'roof']),
               "Always code payments to D SMALLMAN mentioning flat and roof as Director's Loan Account for Beatty Road?")
})

test('the memory list says which way a memory codes', () => {
  assert.equal(directionText(view({ direction: 'out' })), 'Money out')
  assert.equal(directionText(view({ direction: 'in' })), 'Money in')
  assert.equal(directionText(view({ direction: null })), 'Either way')
})

test('a rule on words alone, for a line that names no payee, asks about the lines that mention them', () => {
  assert.equal(promptText(offer({ payee: '', account_name: 'Inter-company Loans' }), '2102 Ltd', ['longcroft']),
               'Always code lines mentioning longcroft to Inter-company Loans for 2102 Ltd?')
})

test('what Always and Update the memory did, said once they are done', () => {
  assert.equal(rememberedText(offer()), 'Remembered: TROOLI LTD lines go to Telephone and Internet.')
  assert.equal(rememberedText(offer({ payee: '', account_name: 'Inter-company Loans' }), ['longcroft']),
               'Remembered: lines mentioning longcroft go to Inter-company Loans.')
  assert.equal(updatedText(view(), 'Office Stationery'), 'Memory updated: TROOLI LTD → Office Stationery.')
})

test('the other lines it would change: none says nothing, one is singular', () => {
  assert.equal(linesText(0), '')
  assert.equal(linesText(1), 'and 1 other line')
  assert.equal(linesText(11), 'and 11 other lines')
})

test('a line a memory codes, coded to another account, asks whether to update the memory or just the line', () => {
  assert.equal(contradictionText(view(), 'Office Stationery'),
               'This line is coded from memory (TROOLI LTD → Telephone and Internet). Update the memory to Office ' +
               'Stationery, or just this line?')
})

test('the memory made from an offer: its payee as written, the words chosen, the row’s direction, no maker', () => {
  const draft = draftFrom(offer(), 12, 'correction', [])
  assert.deepEqual(draft, { payee: 'TROOLI LTD', words: [], direction: 'out', account_code: '7502', how: 'correction',
                            from_row: 12 })
  assert.ok(!('made_by' in draft))   // the server names who made it
  assert.deepEqual(draftFrom(offer({ payee: 'D SMALLMAN' }), 7, 'question', ['roof']),
                   { payee: 'D SMALLMAN', words: ['roof'], direction: 'out', account_code: '7502', how: 'question',
                     from_row: 7 })
  assert.equal(draftFrom(offer({ direction: 'in' }), 7, 'correction', []).direction, 'in')
  assert.equal(draftFrom(offer({ payee: '' }), 7, 'correction', ['longcroft']).payee, '')
})

test('updating a memory keeps what it matches, takes the new account, and replaces it', () => {
  const current = view({ id: 3, payee: 'm meloni', words: ['pay'], direction: 'out' })
  assert.deepEqual(updateDraft(current, offer({ account_code: '2250', account_name: "Director's Loan Account" }), 12, 'correction'),
                   { payee: 'm meloni', words: ['pay'], direction: 'out', account_code: '2250', how: 'correction',
                     from_row: 12, replaces: 3 })
})

test('only a person’s change of a bank or card line’s account is offered to be remembered', () => {
  const statement = { document_type: 'statement' }
  assert.equal(accountToRemember(statement, { account_code: '7502' }), '7502')
  assert.equal(accountToRemember({ document_type: 'receipt' }, { account_code: '7502' }), null)
  assert.equal(accountToRemember(statement, { description: 'Broadband' }), null)
  assert.equal(accountToRemember(statement, { account_code: '' }), null)
  assert.equal(accountToRemember(undefined, { account_code: '7502' }), null)
})

test('the memory list’s heading counts the memories in use and the lines they code this year', () => {
  const forgotten = view({ id: 1, lines: 0, forgotten_at: '2026-11-30T09:00:00+00:00' })
  assert.equal(memoryHeading([view({ lines: 5 }), view({ id: 4, lines: 2 }), forgotten]),
               'Coding memory: 2 memories, coding 7 lines this year')
  assert.equal(memoryHeading([view({ lines: 1 })]), 'Coding memory: 1 memory, coding 1 line this year')
  assert.equal(memoryHeading([]), 'Coding memory: no memories')
  assert.equal(memoryHeading([forgotten]), 'Coding memory: no memories in use')
})

test('another memory whose lines Always would take is named, without a count', () => {
  assert.equal(overlapText(view({ description: 'lines mentioning longcroft', account_name: 'Inter-company Loans', lines: 9 })),
               'Also matched by: lines mentioning longcroft → Inter-company Loans')
})

test('the list marks a memory forgotten, one people keep overriding, and one that overlaps another', () => {
  const roof = view({ id: 4, description: 'D SMALLMAN mentioning roof' })
  const all = [view(), roof]
  assert.deepEqual(memoryMarks(view(), all), [])
  assert.deepEqual(memoryMarks(view({ forgotten_at: '2026-12-03T09:00:00+00:00' }), all), ['Forgotten on 3 Dec 2026'])
  assert.deepEqual(memoryMarks(view({ overridden: 1 }), all), [])
  assert.deepEqual(memoryMarks(view({ overridden: 2 }), all), ['Often overridden'])
  assert.deepEqual(memoryMarks(view({ overlaps: [4, 99] }), all), ['Overlaps with D SMALLMAN mentioning roof'])
})

test('who made a memory, how and when', () => {
  assert.equal(madeText(view()), 'You, correcting a line, 12 Nov 2026')
  assert.equal(madeText(view({ how: 'question' })), 'You, answering a question, 12 Nov 2026')
  assert.equal(madeText(view({ how: 'chat' })), 'You, in the chat, 12 Nov 2026')
})

test('forgetting asks first, naming the memory when it is known', () => {
  // Not "how they were read": a transfer rule, HMRC or the model may code them (review round 1).
  assert.equal(forgetQuestion(view()),
               'Forget TROOLI LTD → Telephone and Internet? The lines it codes go back to how the app codes them ' +
               'without it.')
  assert.equal(forgetQuestion(), 'Forget this memory? The lines it codes go back to how the app codes them without it.')
})

test('a memory made by hand: trimmed, its words split on spaces and commas, lower case, nothing dropped but empties', () => {
  assert.deepEqual(handDraft('  ', ' Longcroft,  FARM ,, ', '2330'),
                   { payee: '', words: ['longcroft', 'farm'], direction: null, account_code: '2330', how: 'by_hand' })
  assert.deepEqual(handDraft(' AMAZON ', '', '7502', 9),
                   { payee: 'AMAZON', words: [], direction: null, account_code: '7502', how: 'by_hand', replaces: 9 })
})

test('forgetting names the memory in the same words wherever it is asked', () => {
  assert.match(forgetQuestion(view({ description: 'TROOLI' })), /^Forget TROOLI → Telephone and Internet\?/)
})

test('changing a memory keeps its direction; adding one has none', () => {
  assert.equal(handDraft('AMAZON', 'kindle', '7504', 9, 'out').direction, 'out')
  assert.equal(handDraft('AMAZON', 'kindle', '7504', 9).direction, null)
})

const line = (id: number, account_code: string) => ({ id, document_type: 'statement', account_code })
const asked = (change: object = {}) =>
  ({ row: line(1, '7502'), account: '7502', how: 'correction' as const, n: 1, ...change })

test('coding a bank line to an account asks, anew for each change', () => {
  const first = askingAfter(null, line(1, '7502'), 1, { account_code: '7502' }, 'correction')
  assert.deepEqual(first, { row: line(1, '7502'), account: '7502', how: 'correction', n: 1 })
  assert.equal(askingAfter(first, line(2, '7504'), 2, { account_code: '7504' }, 'question')?.n, 2)
})

test('a change that is no account change asks nothing, and leaves the question as it was', () => {
  const was = asked()
  assert.equal(askingAfter(null, line(1, '7502'), 1, { include: true }, 'question'), null)
  assert.equal(askingAfter(was, line(1, '7502'), 1, { include: true }, 'question'), was)
  assert.equal(askingAfter(was, { ...line(5, '7000'), document_type: 'invoice' }, 5, { account_code: '7000' }, 'question'), was)
})

test('a change that takes the asked line off the account (Revert) takes the question away', () => {
  assert.equal(askingAfter(asked(), line(1, '7501'), 1, { revert: true }, 'question'), null)
  assert.equal(askingAfter(asked(), line(2, '7501'), 2, { revert: true }, 'question')?.account, '7502')
})

test('a question answered with Always or Update is not asked again for that change', () => {
  const answered = asked({ done: 'Remembered: TROOLI LTD lines go to Telephone and Internet.' })
  assert.equal(askingAfter(answered, line(1, '7502'), 1, { account_code: '7502' }, 'question'), answered)
  // but a different account for the line is a new change
  const other = askingAfter(answered, line(1, '7504'), 1, { account_code: '7504' }, 'correction')
  assert.equal(other?.done, undefined)
  assert.equal(other?.n, 2)
})

test('a memory made by hand says what it would recode before it is saved', () => {
  const preview = (change: Partial<MemoryPreview> = {}): MemoryPreview => ({
    description: 'lines mentioning longcroft', account_name: 'Inter-company Loans', lines: 12, overlaps: [], ...change,
  })
  assert.equal(previewText(preview()), 'This will recode 12 lines of the open years to Inter-company Loans.')
  assert.equal(previewText(preview({ lines: 1 })), 'This will recode 1 line of the open years to Inter-company Loans.')
  assert.equal(previewText(preview({ lines: 0 })),
               'No line of the open years changes now: lines like these will go to Inter-company Loans as they come.')
})

test('the preview is asked for with the draft: its payee, words, direction and the memory it replaces, if any', () => {
  const changing = handDraft('TROOLI LTD', 'broadband, fibre', '7502', 9, 'out')
  assert.deepEqual([...new URLSearchParams(previewQuery(changing))],
                   [['account_code', '7502'], ['payee', 'TROOLI LTD'], ['words', 'broadband'], ['words', 'fibre'],
                    ['direction', 'out'], ['replaces', '9']])
  assert.deepEqual([...new URLSearchParams(previewQuery(handDraft('', 'longcroft', '2330')))],
                   [['account_code', '2330'], ['words', 'longcroft']])
})

// In-app test G3 (8 Dec 2026): the page preset the first word offered when only words could be kept, and that word was
// often one nearly every one of a shop's lines holds ("www", "gbr"): one click made a memory for all of Amazon.
test('no word is chosen for the person: a payee that needs words keeps nothing until they pick some', () => {
  const amazon = offer({ payee: 'AMAZON', refused: 'Amazon sells everything, so a memory for it needs a word to narrow it, like \'kindle\'.',
                         words_choices: [['kindle'], ['ink']], lines: 0 })
  const choices = linesChoices(amazon)
  assert.deepEqual(choices[0], { value: '', label: 'Choose which lines' })   // what the list shows first: no word
  assert.deepEqual(choices.slice(1).map(c => c.value), ['kindle', 'ink'])
  assert.equal(canKeep(amazon, []), false)
  assert.equal(canKeep(amazon, ['kindle']), true)
})

test('where a payee rule can be kept, the list starts on all its lines, and a word narrows it', () => {
  const smallman = offer({ payee: 'D SMALLMAN', words_choices: [['roof']] })
  assert.deepEqual(linesChoices(smallman), [{ value: '', label: 'All D SMALLMAN lines' },
                                            { value: 'roof', label: 'Only those mentioning roof' }])
  assert.equal(canKeep(smallman, []), true)
})

// In-app test G2 (8 Dec 2026): Always for Revolut's money out took its fees off Bank Charges, which the app had right;
// the offer said only how many lines.
test('what Always would do beyond this line names the accounts its lines are on now, most first', () => {
  const two = offer({ payee: 'REVOLUT', lines: 9, from_accounts: [{ code: '7901', name: 'Bank Charges', lines: 7 },
                                                                   { code: '9998', name: 'Suspense', lines: 2 }] })
  assert.equal(reachText(two),
               'That’s this line and 9 other lines in the open years, now on Bank Charges (7) and Suspense (2).')
  assert.equal(reachText(offer({ lines: 4 })), 'That’s this line and 4 other lines in the open years, now on Postage.')
  const three = offer({ lines: 6, from_accounts: [{ code: '7901', name: 'Bank Charges', lines: 3 },
                                                  { code: '9998', name: 'Suspense', lines: 2 },
                                                  { code: '7504', name: 'Office Stationery', lines: 1 }] })
  assert.equal(reachText(three), 'That’s this line and 6 other lines in the open years, now on Bank Charges (3), ' +
                                 'Suspense (2) and Office Stationery (1).')
  assert.equal(reachText(offer({ lines: 0, from_accounts: [] })), '')
})

// In-app test G4 (8 Dec 2026): "lines mentioning received", made from a card's "PAYMENT RECEIVED - THANK YOU", would
// have taken a customer's payment in on the current account.
test('a rule on words alone made from a line is kept for the line’s bank or card, and says so', () => {
  const card = offer({ payee: '', account_name: 'Inter-company Loans', direction: 'in', bank_account: '1240',
                       bank_name: 'Company Credit Card' })
  assert.equal(promptText(card, '3D Planning', ['interco']),
               'Always code lines mentioning interco on Company Credit Card to Inter-company Loans for 3D Planning?')
  assert.equal(rememberedText(card, ['interco']),
               'Remembered: lines mentioning interco on Company Credit Card go to Inter-company Loans.')
  assert.deepEqual(draftFrom(card, 7, 'correction', ['interco']),
                   { payee: '', words: ['interco'], direction: 'in', account_code: '7502', how: 'correction', from_row: 7,
                     bank_account: '1240' })
  // A payee's rule is for every bank, as before.
  const trooli = offer({ bank_account: '1200', bank_name: 'Current Account' })
  assert.equal(draftFrom(trooli, 7, 'correction', []).bank_account, undefined)
  assert.equal(rememberedText(trooli), 'Remembered: TROOLI LTD lines go to Telephone and Internet.')
})

// Controller's ruling on the fix report: Update keeps what the memory matched, its bank too (as final review I1 keeps
// its payee, words and direction), so an old memory for every bank's lines isn't narrowed to the line's bank.
test('updating a memory keeps its bank or card, or none for one kept for every bank', () => {
  const card = offer({ bank_account: '1240', bank_name: 'Company Credit Card' })
  const words = view({ payee: '', words: ['interco'], description: 'lines mentioning interco' })
  assert.equal(updateDraft(words, card, 7, 'correction').bank_account, undefined)   // every bank's, as before
  assert.equal(updateDraft({ ...words, bank_account: '1200' }, card, 7, 'correction').bank_account, '1200')
  assert.equal(updateDraft(view(), card, 7, 'correction').bank_account, undefined)   // a payee's: every bank
})

test('a memory made by hand can be kept for one bank or card, and its preview asks for that', () => {
  const draft = handDraft('', 'longcroft', '2330', undefined, null, '1240')
  assert.equal(draft.bank_account, '1240')
  assert.deepEqual([...new URLSearchParams(previewQuery(draft))],
                   [['account_code', '2330'], ['words', 'longcroft'], ['bank_account', '1240']])
  assert.equal(handDraft('', 'longcroft', '2330', undefined, null, '').bank_account, undefined)   // any account
})

// In-app test G5 (8 Dec 2026): 62 conflicts in three months at Green Courier came from one memory, each asked afresh,
// and the prompt never said the memory kept being overridden.
test('a memory people keep coding otherwise says how often, and can be forgotten from the line', () => {
  const bank = view({ description: 'BANK', account_name: 'Professional Fees', overridden: 5 })
  assert.equal(contradictionText(bank, 'Bank Charges'),
               'This line is coded from memory (BANK → Professional Fees). People have coded its lines otherwise 5 ' +
               'times. Update the memory to Bank Charges, just this line, or forget the memory?')
  assert.equal(overriddenOften(bank), true)
  assert.equal(overriddenOften(view({ overridden: 2 })), true)
  assert.equal(overriddenOften(view({ overridden: 1 })), false)   // this line alone: asked as before
  assert.equal(contradictionText(view({ overridden: 1 }), 'Office Stationery'),
               'This line is coded from memory (TROOLI LTD → Telephone and Internet). Update the memory to Office ' +
               'Stationery, or just this line?')
  assert.equal(forgottenText(bank, 'Bank Charges'),
               'Forgot: BANK → Professional Fees. Its lines go back to how the app codes them without it; this line ' +
               'stays on Bank Charges.')
})

// Controller's ruling on the fix report: Forget this memory on the line asks first, as the row's Forget does.
test('forgetting a memory from the line asks first, naming it and the lines that go back', () => {
  // Not "how they were read": a transfer rule, HMRC or the model may code them (fix round 1).
  assert.equal(forgetFromLineQuestion(view({ description: 'TROOLI', lines: 12 })),
               'Forget the memory TROOLI → Telephone and Internet? Its 12 lines go back to how the app codes them ' +
               'without it.')
  assert.equal(forgetFromLineQuestion(view({ description: 'TROOLI', lines: 1 })),
               'Forget the memory TROOLI → Telephone and Internet? Its 1 line goes back to how the app codes it ' +
               'without the memory.')
  assert.equal(forgetFromLineQuestion(view({ description: 'TROOLI', lines: 0 })),
               'Forget the memory TROOLI → Telephone and Internet? It codes no other line now.')
})

// Fix round 1: a memory kept for one bank is described "TROOLI on Company Credit Card"; the form took its payee from the
// description, so saving the change made a memory for "trooli on company credit card", which matches nothing.
test('the form for changing a memory takes its payee, not its description', () => {
  const card = view({ payee: 'trooli', description: 'TROOLI on Company Credit Card', bank_account: '1240' })
  assert.equal(handPayee(card), 'TROOLI')
  assert.equal(handPayee(view({ payee: 'd smallman', words: ['roof'], description: 'D SMALLMAN mentioning roof' })),
               'D SMALLMAN')
  assert.equal(handPayee(view({ payee: '', words: ['longcroft'], description: 'lines mentioning longcroft' })), '')
  assert.equal(handPayee(undefined), '')
})

// Fix round 1: when Update the memory is refused (an old BANK memory G1 now refuses, one to 2301), Forget is the remedy,
// so it stays offered beside the error, whatever the count.
test('a memory that can’t be updated can still be forgotten from the line', () => {
  assert.equal(offersForget(view({ overridden: 0 }), false), false)
  assert.equal(offersForget(view({ overridden: 0 }), true), true)
  assert.equal(offersForget(view({ overridden: 2 }), false), true)
})
