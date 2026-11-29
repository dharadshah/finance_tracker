// Loads the mutual fund snapshot (holdings, allocation vs target, FIFO tax) for an
// owner. reload() fetches it again. `enabled` = false defers loading (lazy tabs).
import { useEffect, useState } from 'react'
import { getAdvisorSnapshot } from '../api/advisor'
import { ADVISOR_LABELS as L } from '../constants/advisor'

export function useAdvisorSnapshot(owner, enabled = true) {
  const [snap, setSnap]           = useState(null)
  const [error, setError]         = useState(null)
  const [reloads, setReloads]     = useState(0)
  const [loadedKey, setLoadedKey] = useState(null)
  const requestKey = `${owner}:${reloads}`

  useEffect(() => {
    if (!enabled) return
    let live = true
    getAdvisorSnapshot(owner)
      .then((d) => { if (live) { setSnap(d); setError(null) } })
      .catch((e) => live && setError(e.response?.data?.detail || L.LOAD_FAILED))
      .finally(() => live && setLoadedKey(requestKey))
    return () => { live = false }
  }, [owner, requestKey, enabled])

  return {
    snap,
    error,
    loading: enabled && loadedKey !== requestKey,
    reload: () => setReloads((n) => n + 1),
  }
}
