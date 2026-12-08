// The client's coding memory, in words (design of 2026-12-02): the prompt after a person codes a bank or card line
// ("Always code TROOLI LTD lines to Telephone and Internet for Avanti?"), the memory it makes, and the memory list.
// Pure functions, kept apart from the network so node --test can run them (remember.test.ts).
import type { Transaction } from './api'
import type { AccountLines, MemoryDraft, MemoryPreview, MemoryView, RememberOffer, RowChange } from './clients'
import { longDate } from './ledger.ts'

const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`

// The lines a rule codes: a payee's ("TROOLI LTD lines"), narrowed by words ("D SMALLMAN lines mentioning roof"), or
// any line of the bank or card mentioning the words, for a line that names no payee ("lines mentioning interco on
// Company Credit Card").
const linesOf = (payee: string, words: string[], bank?: string | null) => {
  const mentioning = words.length ? ` mentioning ${words.join(' and ')}` : ''
  return payee ? `${payee} lines${mentioning}` : `lines${mentioning}${bank ? ` on ${bank}` : ''}`
}

// The question Always answers: "Always code payments to TROOLI LTD as Telephone and Internet for Avanti?" (money from
// it, for a line coming in), the direction the memory codes. words: those chosen to narrow the rule. A rule on words
// alone ("Always code lines mentioning longcroft on Company Credit Card to …") codes the lines of the row's bank or
// card only.
export const promptText = (offer: RememberOffer, client: string, words: string[] = []) => {
  if (!offer.payee) return `Always code ${linesOf('', words, offer.bank_name)} to ${offer.account_name} for ${client}?`
  const mentioning = words.length ? ` mentioning ${words.join(' and ')}` : ''
  const who = offer.direction === 'out' ? `payments to ${offer.payee}${mentioning}`
    : offer.direction === 'in' ? `money from ${offer.payee}${mentioning}` : linesOf(offer.payee, words)
  return `Always code ${who} as ${offer.account_name} for ${client}?`
}

// Which way a memory codes, as the memory list says it.
export const directionText = (m: Pick<MemoryView, 'direction'>) =>
  m.direction === 'out' ? 'Money out' : m.direction === 'in' ? 'Money in' : 'Either way'

// Which lines a rule codes, as the prompt's list offers them; the first is what it shows at first. Where a payee rule
// can be kept, all the payee's lines; where only words can, a prompt to choose: no word is chosen for the person, since
// the first offered was often one nearly every line of a shop holds ("www", "gbr") and made a memory for all of it.
export const linesChoices = (offer: RememberOffer): { value: string; label: string }[] => [
  { value: '', label: offer.refused ? 'Choose which lines' : `All ${offer.payee} lines` },
  ...offer.words_choices.map(c => ({ value: c.join(' '), label: `Only those mentioning ${c.join(' and ')}` })),
]

// Whether Always can keep the rule with these words: one with no payee rule to fall back on needs some.
export const canKeep = (offer: RememberOffer, words: string[]) => !offer.refused || words.length > 0

// How many other lines Always would recode, after "this line": nothing when there are none.
export const linesText = (n: number) => (n > 0 ? `and ${plural(n, 'other line', 'other lines')}` : '')

// Where those lines are now: "now on Bank Charges" for one account; for several, each with its count, most first.
const fromText = (from: AccountLines[]) => {
  if (!from.length) return ''
  if (from.length === 1) return `, now on ${from[0].name}`
  const each = from.map(a => `${a.name} (${a.lines})`)
  return `, now on ${each.slice(0, -1).join(', ')} and ${each[each.length - 1]}`
}

// What Always would do beyond this line, and to which accounts' lines: "That’s this line and 9 other lines in the
// open years, now on Bank Charges (7) and Suspense (2)." A person sees lines leave an account the app had right before
// they say Always. Nothing when it recodes no other line.
export const reachText = (offer: RememberOffer) => offer.lines > 0
  ? `That’s this line ${linesText(offer.lines)} in the open years${fromText(offer.from_accounts)}.`
  : ''

// A person who codes its lines otherwise this often is telling the memory it is wrong (MemoryView.overridden).
const OFTEN = 2

// Whether people keep coding the memory's lines otherwise: the prompt says how often and offers to forget it.
export const overriddenOften = (m: Pick<MemoryView, 'overridden'>) => m.overridden >= OFTEN

// A line a memory codes, which a person coded to another account: change the memory, or keep the line apart from it;
// and, once people have coded its lines otherwise often (this line among them), how often, and forget it.
export const contradictionText = (current: MemoryView, account: string) => {
  const memory = `This line is coded from memory (${current.description} → ${current.account_name}).`
  return overriddenOften(current)
    ? `${memory} People have coded its lines otherwise ${plural(current.overridden, 'time', 'times')}. ` +
      `Update the memory to ${account}, just this line, or forget the memory?`
    : `${memory} Update the memory to ${account}, or just this line?`
}

// Whether the line's question offers Forget this memory: once people have coded its lines otherwise often, or once
// Update the memory was refused (an old memory today's rules refuse, like one for "Bank" with no words), which leaves
// forgetting it as the remedy.
export const offersForget = (current: MemoryView, updateRefused: boolean) => overriddenOften(current) || updateRefused

// Forget this memory, on a line it codes that a person coded otherwise, asks first, as the row's Forget does: which
// memory, and how many of its lines (the open years', this one no longer among them) go back to how the app codes
// them without it (as read, or as a transfer rule, HMRC's or the model has them).
export const forgetFromLineQuestion = (current: MemoryView) => {
  const memory = `Forget the memory ${current.description} → ${current.account_name}?`
  if (current.lines === 0) return `${memory} It codes no other line now.`
  return current.lines === 1 ? `${memory} Its 1 line goes back to how the app codes it without the memory.`
    : `${memory} Its ${current.lines} lines go back to how the app codes them without it.`
}

// What Forget this memory did: the person's change of the line stands.
export const forgottenText = (current: MemoryView, account: string) =>
  `Forgot: ${current.description} → ${current.account_name}. Its lines go back to how the app codes them without ` +
  `it; this line stays on ${account}.`

// What Always did, said in its place once the memory is kept.
export const rememberedText = (offer: RememberOffer, words: string[] = []) =>
  `Remembered: ${linesOf(offer.payee, words, offer.bank_name)} go to ${offer.account_name}.`

// What Update the memory did.
export const updatedText = (current: MemoryView, account: string) =>
  `Memory updated: ${current.description} → ${account}.`

// Another memory whose lines Always would take (the most specific memory wins). Its count is its own total, not what
// the new memory would take, so none is given.
export const overlapText = (other: MemoryView) => `Also matched by: ${other.description} → ${other.account_name}`

// The bank or card a draft is kept for, when it is kept for one; none says every bank.
const onBank = (bank?: string | null) => (bank ? { bank_account: bank } : {})

// The memory Always makes: the row's payee as written (the server normalises it), the words chosen, in the
// direction of the row, since a payee that both pays and charges the client (a bank's interest and fees, Stripe,
// HMRC) would otherwise have one booked as the other. A rule on words alone is kept for the row's bank or card.
export const draftFrom = (offer: RememberOffer, rowId: number, how: 'correction' | 'question', words: string[]): MemoryDraft =>
  ({ payee: offer.payee, words, direction: offer.direction, account_code: offer.account_code, how, from_row: rowId,
     ...onBank(offer.payee ? null : offer.bank_account) })

// Update the memory: it matches what it did (its payee, words, direction and bank or card, or every bank's lines),
// codes to the account the person chose, and takes the old one's place.
export const updateDraft = (current: MemoryView, offer: RememberOffer, rowId: number,
                            how: 'correction' | 'question'): MemoryDraft =>
  ({ payee: current.payee, words: [...current.words], direction: current.direction, account_code: offer.account_code,
     how, from_row: rowId, replaces: current.id, ...onBank(current.bank_account) })


// The payee field of the form that changes a memory: its payee as the list shows it (upper case), not taken from its
// description, which can name its words and its bank too ("TROOLI on Company Credit Card"); empty for a rule on words
// alone, or a new memory.
export const handPayee = (m?: Pick<MemoryView, 'payee'>) => (m?.payee ? m.payee.toUpperCase() : '')

// A memory made by hand on the list: the payee as typed, the words split on spaces or commas (lower case, the way the
// server keeps them), in either direction, on any bank or the one chosen. replaces: the memory a change takes the
// place of.
export const handDraft = (payee: string, words: string, account: string, replaces?: number,
                          direction: MemoryDraft['direction'] = null, bank = ''): MemoryDraft => ({
  payee: payee.trim(),
  words: words.split(/[\s,]+/).filter(Boolean).map(w => w.toLowerCase()),
  direction,   // a change keeps the memory's direction; the form has no field for it
  account_code: account,
  how: 'by_hand',
  ...(replaces === undefined ? {} : { replaces }),
  ...onBank(bank),
})

// What a memory made by hand would do, said before it is saved (the form's first press): the open years' lines it
// recodes now, or, when it recodes none, that it codes such lines as they come.
export const previewText = (p: MemoryPreview) => p.lines > 0
  ? `This will recode ${plural(p.lines, 'line', 'lines')} of the open years to ${p.account_name}.`
  : `No line of the open years changes now: lines like these will go to ${p.account_name} as they come.`

// The preview's query: the draft as the server checks it, leaving out a payee, direction, memory replaced or bank it
// hasn't.
export const previewQuery = (d: MemoryDraft) => String(new URLSearchParams([
  ['account_code', d.account_code],
  ...(d.payee ? [['payee', d.payee]] : []),
  ...d.words.map(w => ['words', w]),
  ...(d.direction ? [['direction', d.direction]] : []),
  ...(d.replaces != null ? [['replaces', String(d.replaces)]] : []),
  ...(d.bank_account ? [['bank_account', d.bank_account]] : []),
]))

// The question a page is asking about a line just coded (the prompt after a change): the row as the year now has it,
// the account chosen, how, which asking it is (n), and what was said once it was answered (done).
export interface Asked<R> {
  row: R
  account: string
  how: 'correction' | 'question'
  n: number
  done?: string
}

// Whether to ask after a change, given the question being asked now (was): a bank or card line coded to an account asks
// anew (n + 1); the same account again, after the question was answered, does not; a change that takes the asked line
// off that account (Revert) takes the question away; any other change leaves it as it is.
export function askingAfter<R extends Pick<Transaction, 'document_type' | 'account_code'> & { id: number }>(
  was: Asked<R> | null, row: R | undefined, rowId: number, change: RowChange, how: Asked<R>['how'],
): Asked<R> | null {
  const account = accountToRemember(row, change)
  if (row && account) {
    if (was?.done !== undefined && was.row.id === row.id && was.account === account) return was
    return { row, account, how, n: (was?.n ?? 0) + 1 }
  }
  return was?.row.id === rowId && row?.account_code !== was.account ? null : was
}

// The account a person's change codes a bank or card line to, which the page then offers to remember; null for any
// other change, or another kind of row.
export const accountToRemember = (row: Pick<Transaction, 'document_type'> | undefined, change: RowChange): string | null =>
  row?.document_type === 'statement' && change.account_code ? change.account_code : null

// The memory list's heading: the memories in use, and the lines of the year they code.
export function memoryHeading(memories: MemoryView[]): string {
  const used = memories.filter(m => !m.forgotten_at)
  if (!used.length) return memories.length ? 'Coding memory: no memories in use' : 'Coding memory: no memories'
  const lines = used.reduce((sum, m) => sum + m.lines, 0)
  return `Coding memory: ${plural(used.length, 'memory', 'memories')}, coding ${plural(lines, 'line', 'lines')} this year`
}

// What the list says beside a memory: forgotten, often overridden, or matching lines another memory codes too.
export function memoryMarks(m: MemoryView, all: MemoryView[]): string[] {
  if (m.forgotten_at) return [`Forgotten on ${longDate(m.forgotten_at.slice(0, 10))}`]
  const others = m.overlaps.flatMap(id => all.filter(o => o.id === id).map(o => o.description))
  return [...(overriddenOften(m) ? ['Often overridden'] : []),
          ...(others.length ? [`Overlaps with ${others.join(', ')}`] : [])]
}

const HOW: Record<MemoryView['how'], string> = {
  correction: 'correcting a line', question: 'answering a question', chat: 'in the chat', by_hand: 'by hand',
  imported: 'imported',
}

// Who made a memory, how and when: "You, correcting a line, 12 Nov 2026". One shared sign-in names no one, so the
// server's "user" is the person reading.
export const madeText = (m: MemoryView) =>
  `${m.made_by === 'user' ? 'You' : m.made_by}, ${HOW[m.how] ?? m.how}, ${longDate(m.made_at.slice(0, 10))}`

// Forget asks first, on the memory list and on a remembered row: its lines go back to how the app codes them without
// it (as read, or as a transfer rule, HMRC's or the model has them).
export const forgetQuestion = (m?: MemoryView) =>
  `${m ? `Forget ${m.description} → ${m.account_name}?` : 'Forget this memory?'} The lines it codes go back to how the ` +
  'app codes them without it.'
