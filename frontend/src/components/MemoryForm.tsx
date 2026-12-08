'use client'

import { useState, type FormEvent } from 'react'
import { useClientYear } from '@/components/ClientYearContext'
import { useAccountChoices } from '@/components/useAccountChoices'
import { accountList } from '@/lib/clientRules'
import { makeMemory, previewMemory, type MemoryPreview, type MemoryView } from '@/lib/clients'
import { handDraft, overlapText, previewText } from '@/lib/remember'

const message = (e: unknown) => (e instanceof Error ? e.message : String(e))

// A memory made by hand on the client's list: a payee, words, or both, the bank or card whose lines it codes (any, or
// one of the client's), and the account their lines go to. With `changing`, it is that memory's form, prefilled;
// saving makes the new memory and forgets the old in one write.
// Save first says what it would do (the lines it recodes, the memories it takes them from); Save this memory keeps
// it. Changing a field takes the preview away, so what is saved is what was shown.
export default function MemoryForm({ changing, onSaved, onCancel }: {
  changing?: MemoryView
  onSaved: () => Promise<void> | void
  onCancel: () => void
}) {
  const { client } = useClientYear()
  const choices = useAccountChoices(true)
  const [payee, setPayee] = useState(changing?.payee ? changing.description.split(' mentioning ')[0] : '')
  const [words, setWords] = useState(changing?.words.join(' ') ?? '')
  const [account, setAccount] = useState(changing?.account_code ?? '')
  const [bank, setBank] = useState(changing?.bank_account ?? '')
  const [working, setWorking] = useState(false)
  const [error, setError] = useState('')
  const [preview, setPreview] = useState<MemoryPreview | null>(null)
  const options = accountList(choices, { code: changing?.account_code ?? '', name: changing?.account_name }, account)
  const edit = (set: (value: string) => void) => (value: string) => { set(value); setPreview(null) }

  const submit = async (e: FormEvent) => {
    e.preventDefault()
    if (!account) { setError('Choose the account its lines go to.'); return }
    setWorking(true)
    setError('')
    const draft = handDraft(payee, words, account, changing?.id, changing?.direction, bank)
    try {
      if (!preview) {
        setPreview(await previewMemory(client.id, draft))
        setWorking(false)
        return
      }
      await makeMemory(client.id, draft)
      await onSaved()
    } catch (err) {
      setError(message(err))
      setWorking(false)
    }
  }

  return (
    <form className="memory-form" onSubmit={submit} noValidate
          aria-label={changing ? `Change ${changing.description}` : 'Add a memory'}>
      <label>
        <span>Payee (optional)</span>
        <input className="input" value={payee} onChange={e => edit(setPayee)(e.target.value)}
               placeholder="e.g. TROOLI" />
      </label>
      <label>
        <span>Words (optional)</span>
        <input className="input" value={words} onChange={e => edit(setWords)(e.target.value)}
               placeholder="e.g. longcroft, roof" />
      </label>
      <label>
        <span>On</span>
        <select className="input" value={bank} onChange={e => edit(setBank)(e.target.value)}>
          <option value="">Any account</option>
          {client.bank_accounts.map(b => <option key={b.code} value={b.code}>{b.name}</option>)}
        </select>
      </label>
      <label>
        <span>Account</span>
        <select className="input" value={account} onChange={e => edit(setAccount)(e.target.value)}>
          {!account && <option value="">Choose an account</option>}
          {options.map(a => <option key={a.code} value={a.code}>{a.name}</option>)}
        </select>
      </label>
      {error && <div className="field-error" role="alert">{error}</div>}
      {preview && (
        <div className="small" role="status">
          <p>{previewText(preview)}</p>
          {preview.overlaps.map(o => <p key={o.id} className="muted">{overlapText(o)}</p>)}
        </div>
      )}
      <span className="issue-actions">
        <button type="submit" className="btn btn-small btn-primary" disabled={working}>
          {working ? (preview ? 'Saving…' : 'Checking…') : preview ? 'Save this memory' : 'Save'}
        </button>
        <button type="button" className="btn btn-small" disabled={working} onClick={onCancel}>Cancel</button>
      </span>
    </form>
  )
}
