'use client'

import { useState, type FormEvent } from 'react'
import { useClientYear } from '@/components/ClientYearContext'
import { useAccountChoices } from '@/components/useAccountChoices'
import { accountList } from '@/lib/clientRules'
import { makeMemory, type MemoryView } from '@/lib/clients'
import { handDraft } from '@/lib/remember'

const message = (e: unknown) => (e instanceof Error ? e.message : String(e))

// A memory made by hand on the client's list: a payee, words, or both, and the account their lines go to. With
// `changing`, it is that memory's form, prefilled; saving makes the new memory and forgets the old in one write.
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
  const [working, setWorking] = useState(false)
  const [error, setError] = useState('')
  const options = accountList(choices, { code: changing?.account_code ?? '', name: changing?.account_name }, account)

  const submit = async (e: FormEvent) => {
    e.preventDefault()
    if (!account) { setError('Choose the account its lines go to.'); return }
    setWorking(true)
    setError('')
    try {
      await makeMemory(client.id, handDraft(payee, words, account, changing?.id, changing?.direction))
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
        <input className="input" value={payee} onChange={e => setPayee(e.target.value)} placeholder="e.g. TROOLI" />
      </label>
      <label>
        <span>Words (optional)</span>
        <input className="input" value={words} onChange={e => setWords(e.target.value)}
               placeholder="e.g. longcroft, roof" />
      </label>
      <label>
        <span>Account</span>
        <select className="input" value={account} onChange={e => setAccount(e.target.value)}>
          {!account && <option value="">Choose an account</option>}
          {options.map(a => <option key={a.code} value={a.code}>{a.name}</option>)}
        </select>
      </label>
      {error && <div className="field-error" role="alert">{error}</div>}
      <span className="issue-actions">
        <button type="submit" className="btn btn-small btn-primary" disabled={working}>{working ? 'Saving…' : 'Save'}</button>
        <button type="button" className="btn btn-small" disabled={working} onClick={onCancel}>Cancel</button>
      </span>
    </form>
  )
}
