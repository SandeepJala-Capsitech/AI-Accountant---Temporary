'use client'

import { useState, type ReactNode } from 'react'
import { useClientYear } from '@/components/ClientYearContext'
import EditRowDialog from '@/components/EditRowDialog'
import RememberPrompt, { type Asking } from '@/components/RememberPrompt'
import type { Transaction } from '@/lib/api'
import { addManualRows, changeRow, type Ledger, type RowChange, type SavedRow } from '@/lib/clients'
import { lineTemplate, newRowFrom, type EditDraft } from '@/lib/clientRules'
import { accountToRemember } from '@/lib/remember'

// The prompt to remember a line's coding, and the row it is about, for the page to show under that row; or, away
// from it, naming the line (show(true)).
export interface RememberPromptFor {
  rowId: number
  show: (named?: boolean) => ReactNode
}

// Edit a row, or add one (a transaction of its own, or a line of a row's document), in a dialog: the same two
// dialogs wherever a row can be edited, so Edit and Add line do one thing on every page. The year's ledger is shown
// as the API returns it. Render `dialogs` once in the page.
// After a person codes a bank or card line to an account, with Edit or by choosing the account an issue asks for
// (remember, called once the page's own change is answered), the page shows `prompt` under the row: Always, or Just
// this once.
export function useRowDialogs(): {
  edit: (row: SavedRow) => void
  add: (lineOf: SavedRow | null) => void
  remember: (next: Ledger, rowId: number, change: RowChange) => void
  prompt: RememberPromptFor | null
  dialogs: ReactNode
} {
  const { client, year, show } = useClientYear()
  const [editing, setEditing] = useState<SavedRow | null>(null)
  const [adding, setAdding] = useState<{ template: Transaction; title: string } | null>(null)   // a row being added
  // The line just coded, to remember or not; n tells one asking from the next about the same line.
  const [asking, setAsking] = useState<(Asking & { n: number; done?: string }) | null>(null)
  const add = (lineOf: SavedRow | null) => setAdding({
    template: lineTemplate(lineOf),
    title: lineOf ? `Add a line to ${lineOf.counterparty ?? 'this document'}` : 'Add a transaction',
  })
  // A change to a row, answered with the year: a bank or card line coded to an account asks whether to remember it;
  // a change that takes the line being asked about off that account (Revert) takes the question away.
  const offer = (next: Ledger, rowId: number, change: RowChange, how: Asking['how']) => {
    const row = next.transactions.find(r => r.id === rowId)
    const account = accountToRemember(row, change)
    if (row && account) setAsking(was => ({ row, account, how, n: (was?.n ?? 0) + 1 }))   // a new change asks anew
    else setAsking(was => (was?.row.id === rowId && row?.account_code !== was.account ? null : was))
  }
  const saveNew = async (draft: EditDraft) => {
    if (!adding) return
    const next = await addManualRows(client.id, [newRowFrom(draft, adding.template)], year.start)
    setAdding(null)
    show(next)
  }
  const saveRow = async (change: RowChange) => {   // the dialog shows its own Saving… and any error
    if (!editing) return
    const next = await changeRow(client.id, editing.id, change)
    setEditing(null)
    show(next)
    offer(next, editing.id, change, 'correction')
  }
  const dialogs = (
    <>
      {editing && (
        <EditRowDialog row={editing} client={client} onCancel={() => setEditing(null)} onSave={saveRow} />
      )}
      {adding && (
        <EditRowDialog row={adding.template} client={client} title={adding.title}
                       onCancel={() => setAdding(null)} onAdd={saveNew} />
      )}
    </>
  )
  const prompt = asking && {
    rowId: asking.row.id,
    show: (named = false) => <RememberPrompt key={asking.n} asking={asking} named={named} done={asking.done}
                          onDone={said => setAsking(was => (was?.n === asking.n ? { ...was, done: said } : was))}
                          onClose={() => setAsking(null)} />,
  }
  return { edit: setEditing, add, remember: (next, rowId, change) => offer(next, rowId, change, 'question'), prompt, dialogs }
}
