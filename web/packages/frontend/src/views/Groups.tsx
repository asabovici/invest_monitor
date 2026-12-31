import { useEffect, useState } from 'react'
import {
  ApiError, deleteGroup, fetchGroups, fetchPortfolios, saveGroup, setGroupMembers,
  type GroupInfo,
} from '../api'

/** Mirrors `clean_name` in `src/services/names.py`. Checked here only so a typo is
 *  caught before the round trip; the API stays the authority. */
function nameProblem(raw: string): string | null {
  const name = raw.trim()
  if (!name) return 'Give the group a name.'
  if (name === '.' || name === '..') return '“.” and “..” can’t be used as a name.'
  // eslint-disable-next-line no-control-regex -- control characters are exactly what is refused
  if (/[/\\\u0000-\u001f\u007f]/.test(name)) return 'A name can’t contain / or \\ or control characters.'
  if (name.length > 64) return 'A name is limited to 64 characters.'
  return null
}

const asError = (e: unknown) => (e instanceof ApiError ? e : new ApiError(0, String(e)))
const byName = (a: GroupInfo, b: GroupInfo) => a.name.localeCompare(b.name)
const sameSet = (a: string[], b: Set<string>) => a.length === b.size && a.every((x) => b.has(x))

/** `onChanged` tells the app a group was created, saved or deleted (with its
 *  name when deleted), so the rail's group list can be refetched. */
export function Groups(
  { dataDir, onChanged }: { dataDir: string; onChanged: (deleted?: string) => void },
) {
  const [groups, setGroups] = useState<GroupInfo[] | null>(null)
  const [portfolios, setPortfolios] = useState<string[]>([])
  const [loadError, setLoadError] = useState<ApiError | null>(null)

  const [name, setName] = useState('')
  const [description, setDescription] = useState('')
  const [creating, setCreating] = useState(false)
  const [formError, setFormError] = useState<string | null>(null)
  const [created, setCreated] = useState<string | null>(null)

  // The parent mounts this per dataset (`key` in App.tsx), so a dataset switch
  // starts from empty state; nothing needs resetting here.
  useEffect(() => {
    let live = true
    Promise.all([fetchGroups(dataDir), fetchPortfolios(dataDir)])
      .then(([gs, ps]) => {
        if (!live) return
        setGroups([...gs].sort(byName))
        setPortfolios(ps.map((p) => p.name).sort((a, b) => a.localeCompare(b)))
      })
      .catch((e) => live && setLoadError(asError(e)))
    return () => { live = false }
  }, [dataDir])

  if (loadError) {
    return (
      <div className="card state">
        <h2>Can’t load groups</h2>
        <p>{loadError.status === 0 ? 'The API isn’t responding.' : loadError.message}</p>
        {loadError.status === 0 && (
          <p className="sub">Start it with <code>uv run invest-monitor serve</code>, then reload.</p>
        )}
      </div>
    )
  }

  const upsert = (g: GroupInfo) =>
    setGroups((l) => [...(l ?? []).filter((x) => x.name !== g.name), g].sort(byName))

  const create = (e: React.FormEvent) => {
    e.preventDefault()
    const problem = nameProblem(name)
    if (problem) { setFormError(problem); return }
    const clean = name.trim()
    // Saving an existing name would overwrite its description with whatever is typed here.
    if ((groups ?? []).some((g) => g.name === clean)) {
      setFormError(`A group named “${clean}” is already listed below. Edit it there.`)
      return
    }
    setFormError(null); setCreated(null); setCreating(true)
    saveGroup(clean, description.trim(), dataDir)
      .then((g) => { upsert(g); setCreated(g.name); setName(''); setDescription(''); onChanged() })
      .catch((err) => setFormError(asError(err).message))
      .finally(() => setCreating(false))
  }

  return (
    <div className="stack">
      <section className="card pad">
        <h2 className="h2">New group</h2>
        <form onSubmit={create} noValidate>
          <div className="controls">
            <div className="field">
              <label htmlFor="gr-name">Name</label>
              <input id="gr-name" type="text" value={name} autoComplete="off" maxLength={80}
                     onChange={(e) => setName(e.target.value)} />
            </div>
            <div className="field">
              <label htmlFor="gr-desc">Description (optional)</label>
              <input id="gr-desc" type="text" value={description} autoComplete="off"
                     style={{ width: 260 }} onChange={(e) => setDescription(e.target.value)} />
            </div>
            <button type="submit" className="seg" aria-pressed="true"
                    disabled={creating || groups === null} style={{ alignSelf: 'flex-end' }}>
              {creating ? 'Creating…' : 'Create group'}
            </button>
          </div>
          {formError && (
            <p role="alert" style={{ color: 'var(--neg)', margin: '12px 0 0' }}>{formError}</p>
          )}
          {created && (
            <p className="sub" style={{ margin: '12px 0 0' }}>
              Created “{created}”. Tick its portfolios below and save.
            </p>
          )}
        </form>
      </section>

      {groups === null && <div className="card skeleton" style={{ height: 200 }}
                               aria-busy="true" aria-label="Loading groups" />}

      {groups !== null && groups.length === 0 && (
        <div className="card state">
          <h2>No groups</h2>
          <p>A group tags portfolios that belong together, such as Taxable or Retirement. Create one above.</p>
        </div>
      )}

      {groups !== null && groups.map((g) => (
        <GroupCard key={g.name} group={g} portfolios={portfolios} dataDir={dataDir}
                   onSaved={(saved) => { upsert(saved); onChanged() }}
                   onDeleted={() => {
                     setGroups((l) => (l ?? []).filter((x) => x.name !== g.name))
                     onChanged(g.name)
                   }} />
      ))}
    </div>
  )
}

function GroupCard(
  { group, portfolios, dataDir, onSaved, onDeleted }: {
    group: GroupInfo
    portfolios: string[]
    dataDir: string
    onSaved: (g: GroupInfo) => void
    onDeleted: () => void
  },
) {
  const [desc, setDesc] = useState(group.description)
  const [members, setMembers] = useState<Set<string>>(() => new Set(group.members))
  const [saving, setSaving] = useState(false)
  const [armed, setArmed] = useState(false)
  const [deleting, setDeleting] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [saved, setSaved] = useState(false)

  // Members the portfolio list no longer has (it should not happen, deleting a portfolio
  // clears its memberships) stay listed so they can be unticked; the server refuses them otherwise.
  const options = [...portfolios, ...group.members.filter((m) => !portfolios.includes(m))]
  const descChanged = desc.trim() !== group.description
  const membersChanged = !sameSet(group.members, members)
  const busy = saving || deleting

  const toggle = (p: string) => {
    setSaved(false)
    setMembers((s) => {
      const next = new Set(s)
      if (next.has(p)) next.delete(p); else next.add(p)
      return next
    })
  }

  const save = async () => {
    setError(null); setSaved(false); setSaving(true)
    let latest = group
    try {
      if (membersChanged) {
        latest = await setGroupMembers(group.name, options.filter((p) => members.has(p)), dataDir)
        onSaved(latest)
      }
      if (descChanged) {
        latest = await saveGroup(group.name, desc.trim(), dataDir)
        onSaved(latest)
      }
      setSaved(true)
    } catch (err) {
      const msg = asError(err).message
      setError(membersChanged && latest.members !== group.members
        ? `The members were saved, but the description was not: ${msg}` : msg)
    } finally {
      setSaving(false)
    }
  }

  const remove = () => {
    setError(null); setDeleting(true)
    deleteGroup(group.name, dataDir)
      .then(onDeleted)
      .catch((err) => { setError(asError(err).message); setDeleting(false); setArmed(false) })
  }

  return (
    <section className="card pad">
      <h2 className="h2">{group.name} — {group.member_count} portfolio{group.member_count === 1 ? '' : 's'}</h2>
      <div className="controls">
        <div className="field">
          <label htmlFor={`gr-desc-${group.name}`}>Description</label>
          <input id={`gr-desc-${group.name}`} type="text" value={desc} autoComplete="off"
                 style={{ width: 300 }} disabled={busy}
                 onChange={(e) => { setDesc(e.target.value); setSaved(false) }} />
        </div>
      </div>

      <fieldset style={{ border: 0, padding: 0, margin: '14px 0 0' }} disabled={busy}>
        <legend className="sub" style={{ padding: 0, marginBottom: 6 }}>Members</legend>
        {options.length === 0 && <p className="sub">There are no portfolios yet.</p>}
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: '6px 18px' }}>
          {options.map((p) => (
            <label key={p} style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
              <input type="checkbox" checked={members.has(p)} onChange={() => toggle(p)} />
              {p}{!portfolios.includes(p) && <span className="sub"> (no longer exists)</span>}
            </label>
          ))}
        </div>
      </fieldset>

      <div className="controls" style={{ marginTop: 14 }}>
        <button type="button" className="seg" aria-pressed="true"
                disabled={busy || (!descChanged && !membersChanged)} onClick={save}>
          {saving ? 'Saving…' : 'Save'}
        </button>
        {!armed ? (
          <button type="button" className="seg" aria-pressed="false" disabled={busy}
                  onClick={() => { setArmed(true); setError(null) }}>
            Delete…
          </button>
        ) : (
          <>
            <button type="button" className="seg" aria-pressed="true" disabled={busy} onClick={remove}>
              {deleting ? 'Deleting…' : 'Click again to delete the group'}
            </button>
            <button type="button" className="seg" aria-pressed="false" disabled={busy}
                    onClick={() => setArmed(false)}>
              Cancel
            </button>
          </>
        )}
        {saved && !busy && <span className="sub">Saved.</span>}
      </div>
      {armed && (
        <p className="sub" style={{ margin: '10px 0 0' }}>
          This removes the group and its memberships. The portfolios themselves are not touched.
        </p>
      )}
      {error && <p role="alert" style={{ color: 'var(--neg)', margin: '12px 0 0' }}>{error}</p>}
    </section>
  )
}
