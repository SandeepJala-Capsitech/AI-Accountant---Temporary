'use client'

import { useEffect, useState, type ReactNode } from 'react'
import { useClientYear } from '@/components/ClientYearContext'
import { ApiError } from '@/lib/api'
import { makeMemory, rememberOffer, type MemoryDraft, type RememberOffer, type SavedRow } from '@/lib/clients'
import {
  contradictionText, draftFrom, linesText, overlapText, promptText, rememberedText, updateDraft, updatedText,
} from '@/lib/remember'

const message = (e: unknown) => (e instanceof Error ? e.message : String(e))

// A bank or card line a person just coded: the row as the year now has it, the account they chose, and how (Edit is a
// correction; choosing the account on an issue answers its question).
export interface Asking {
  row: SavedRow
  account: string
  how: 'correction' | 'question'
}

// After a person codes a bank or card line, one line under it: keep that as the client's memory (Always), which codes
// every line like it in the open years from then on, or not (Just this once). A payee whose lines read differently
// can be narrowed to those mentioning a word. A payee no rule can be made for on its own (a shop that sells
// everything, or no payee at all) says why, and offers only a rule on words, or nothing. A line a memory codes asks
// whether to update the memory or change just this line. An account no memory can keep (a bank, Suspense) asks nothing.
// Shown away from the row (named), it names the line first.
export default function RememberPrompt({ asking, named = false, done: answered = '', onDone, onClose }: {
  asking: Asking
  named?: boolean
  done?: string             // what was said when it was answered: the question does not come back on this page visit
  onDone: (said: string) => void
  onClose: () => void
}) {
  const { client, reload } = useClientYear()
  const { row, account, how } = asking
  const [first, setFirst] = useState<RememberOffer | null>(null)   // the offer for the payee alone: what can be kept
  const [words, setWords] = useState<string[]>([])                  // the words chosen to narrow the rule
  const [narrowed, setNarrowed] = useState<{ words: string; offer: RememberOffer } | null>(null)   // its offer
  const [working, setWorking] = useState(false)
  const [done, setDone] = useState(answered)
  const [error, setError] = useState('')
  const wordsKey = words.join(' ')

  useEffect(() => {
    if (answered) return
    let current = true
    rememberOffer(client.id, row.id, account)
      .then(found => {
        if (!current) return
        // The memory that codes the line codes it to this account already: there is nothing to ask.
        if (found.current && found.current.account_code === found.account_code) { onClose(); return }
        setFirst(found)
        // Only words can be remembered: the first choice is offered.
        if (!found.current && found.refused && found.words_choices.length) setWords(found.words_choices[0])
      })
      .catch(e => {
        if (!current) return
        if (e instanceof ApiError && e.code === 'invalid_input') onClose()   // an account no memory keeps
        else setError(message(e))
      })
    return () => { current = false }
  }, [client.id, row.id, account])   // eslint-disable-line react-hooks/exhaustive-deps

  // The narrower rule's offer: how many lines it would recode.
  useEffect(() => {
    if (!wordsKey) return
    let current = true
    rememberOffer(client.id, row.id, account, wordsKey.split(' '))
      .then(found => { if (current) setNarrowed({ words: wordsKey, offer: found }) })
      .catch(e => { if (current) setError(message(e)) })
    return () => { current = false }
  }, [client.id, row.id, account, wordsKey])

  const keep = async (draft: MemoryDraft, said: string) => {
    setWorking(true)
    setError('')
    try {
      await makeMemory(client.id, draft)
      setDone(said)
      onDone(said)
      await reload()   // the memory recodes the payee's other lines
    } catch (e) {
      setError(message(e))
    } finally {
      setWorking(false)
    }
  }

  const box = (children: ReactNode) => (
    <div className="remember-prompt" role="group" aria-label="Remember this coding">
      {named && <div className="muted small">{row.description}</div>}
      {children}
    </div>
  )
  // The question and what is said once it is answered are announced; the region is there before either appears.
  const live = (content: ReactNode) => <div aria-live="polite">{content}</div>
  if (done) return live(box(<span>{done}</span>))
  if (error) {
    return live(box(<>
      <span className="field-error">{error}</span>
      <span className="issue-actions"><button type="button" className="btn btn-small" onClick={onClose}>Close</button></span>
    </>))
  }
  if (!first) return live(null)

  const current = first.current
  if (current) {
    return live(box(<>
      <span>{contradictionText(current, first.account_name)}</span>
      <span className="issue-actions">
        <button type="button" className="btn btn-small btn-primary" disabled={working}
                onClick={() => keep(updateDraft(current, first, row.id, how), updatedText(current, first.account_name))}>
          {working ? 'Saving…' : 'Update the memory'}
        </button>
        <button type="button" className="btn btn-small" disabled={working} onClick={onClose}>Just this line</button>
      </span>
    </>))
  }

  const choices = first.words_choices
  // Nothing can be remembered: the payee can't be, and no words tell its lines apart.
  if (first.refused && !choices.length) {
    return live(box(<>
      <span>{first.refused}</span>
      <span className="issue-actions">
        <button type="button" className="btn btn-small" onClick={onClose}>Just this once</button>
      </span>
    </>))
  }

  // The offer for the rule as chosen; while a narrower one is being counted, none.
  const shown = !wordsKey ? first : narrowed?.words === wordsKey ? narrowed.offer : null
  return live(box(<>
    {first.refused && <div className="muted">{first.refused}</div>}
    <span>{promptText(first, client.name, words)}</span>
    {shown && shown.lines > 0 && <span className="muted"> That’s this line {linesText(shown.lines)} in the open years.</span>}
    {shown?.overlaps.map(other => <div key={other.id} className="muted small">{overlapText(other)}</div>)}
    <span className="issue-actions">
      {choices.length > 0 && (
        <select className="input issue-choice" aria-label="Which lines" value={wordsKey} disabled={working}
                onChange={e => setWords(e.target.value ? e.target.value.split(' ') : [])}>
          {!first.refused && <option value="">All {first.payee} lines</option>}
          {choices.map(c => <option key={c.join(' ')} value={c.join(' ')}>Only those mentioning {c.join(' and ')}</option>)}
        </select>
      )}
      <button type="button" className="btn btn-small btn-primary" disabled={working || !shown}
              onClick={() => keep(draftFrom(first, row.id, how, words), rememberedText(first, words))}>
        {working ? 'Saving…' : 'Always'}
      </button>
      <button type="button" className="btn btn-small" disabled={working} onClick={onClose}>Just this once</button>
    </span>
  </>))
}
