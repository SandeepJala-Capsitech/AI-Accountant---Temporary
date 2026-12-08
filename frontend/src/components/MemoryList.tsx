'use client'

import { useEffect, useState } from 'react'
import { useClientYear } from '@/components/ClientYearContext'
import { useConfirm } from '@/components/ConfirmDialog'
import MemoryForm from '@/components/MemoryForm'
import { forgetMemory, listMemories, type MemoryView } from '@/lib/clients'
import { directionText, forgetQuestion, madeText, memoryHeading, memoryMarks } from '@/lib/remember'

const message = (e: unknown) => (e instanceof Error ? e.message : String(e))

// The client's coding memory, on the Overview, folded until opened: each memory, what it matches, the account, who
// made it and when, the year's lines it codes, and Change and Forget; Add a memory makes one by hand. One that matches lines another codes too, one people keep
// overriding, and one forgotten are marked. A closed year or an archived client lists them with no Forget.
export default function MemoryList() {
  const { client, year, ledger, reload } = useClientYear()
  const { ask, dialog } = useConfirm()
  const [memories, setMemories] = useState<MemoryView[] | null>(null)
  const [error, setError] = useState('')
  const [forgetting, setForgetting] = useState<number | null>(null)
  // The form open: for a new memory, or to change the one whose id it holds.
  const [formFor, setFormFor] = useState<'new' | number | null>(null)
  const readOnly = year.closed || client.archived

  // They are counted over the year's rows, so they are read again whenever the rows are.
  useEffect(() => {
    let current = true
    listMemories(client.id, year.start)
      .then(found => { if (current) { setMemories(found); setError('') } })
      .catch(e => { if (current) setError(message(e)) })
    return () => { current = false }
  }, [client.id, year.start, ledger])

  // Its lines go back to how the app codes them without it once the year is read again.
  const forget = async (m: MemoryView) => {
    if (!(await ask(forgetQuestion(m), 'Forget'))) return
    setForgetting(m.id)
    setError('')
    try {
      await forgetMemory(client.id, m.id)
      await reload()
    } catch (e) {
      setError(message(e))
    } finally {
      setForgetting(null)
    }
  }

  // A saved memory is listed at once, and its lines are coded once the year is read again.
  const saved = async () => {
    setFormFor(null)
    await reload()
  }
  const label = (m: MemoryView) => `${m.description} → ${m.account_name}`

  return (
    <>
      <details className="card section memory-list">
        <summary><h2>{memories ? memoryHeading(memories) : 'Coding memory'}</h2></summary>
        {error && <div className="notice notice-error">{error}</div>}
        {!memories && !error && <p className="muted">Loading the client’s memories…</p>}
        {memories?.length === 0 && (
          <p className="muted small">
            None yet. When you change a bank or card line’s account, choose Always to code every line like it that way.
          </p>
        )}
        {!!memories?.length && (
          <div className="table-card">
            <table className="table">
              <thead>
                <tr>
                  <th>What it matches</th>
                  <th>Direction</th>
                  <th>Account</th>
                  <th>Made</th>
                  <th className="num">Lines this year</th>
                  <th aria-label="Change or forget" />
                </tr>
              </thead>
              <tbody>
                {memories.map(m => (
                  <tr key={m.id} className={m.forgotten_at ? 'memory-forgotten' : undefined}>
                    <td>
                      {m.description}
                      {memoryMarks(m, memories).map(mark => (
                        <div key={mark}>
                          <span className={`badge ${mark === 'Often overridden' ? 'badge-warn' : 'badge-muted'}`}>{mark}</span>
                        </div>
                      ))}
                    </td>
                    <td>{directionText(m)}</td>
                    <td>{m.account_name}</td>
                    <td className="small">{madeText(m)}</td>
                    <td className="num">{m.forgotten_at ? '—' : m.lines}</td>
                    <td className="num">
                      {!m.forgotten_at && !readOnly && (
                        <>
                          <button type="button" className="btn btn-small" aria-label={`Change ${label(m)}`}
                                  disabled={forgetting !== null} onClick={() => setFormFor(m.id)}>Change</button>
                          {' '}
                          <button type="button" className="btn btn-small" aria-label={`Forget ${label(m)}`}
                                  disabled={forgetting !== null} onClick={() => forget(m)}>
                            {forgetting === m.id ? 'Forgetting…' : 'Forget'}
                          </button>
                        </>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {!readOnly && memories && (formFor === null ? (
          <p><button type="button" className="btn btn-small" onClick={() => setFormFor('new')}>Add a memory</button></p>
        ) : (
          <MemoryForm key={formFor} changing={memories.find(m => m.id === formFor)} onSaved={saved}
                      onCancel={() => setFormFor(null)} />
        ))}
      </details>
      {dialog}
    </>
  )
}
