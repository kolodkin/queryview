import { useEffect, useState } from 'react'

import { gitState, onGitSync, type GitItem, type GitState } from './gitsync'
import { activeWorkspace } from './session'

// Whether an item of `kind` holds files no commit has (docs/user_guide/gitsync.md,
// "Committing"): its page marks it, and keeps Save on so the files can be committed.
// Reloaded when this tab saves, syncs or restores.
export function useUncommitted(kind: GitItem['kind']): (name: string) => boolean {
  const [git, setGit] = useState<GitState | null>(null)
  useEffect(() => {
    const load = () => void gitState(activeWorkspace()).then(setGit)
    load()
    return onGitSync(load)
  }, [])
  return (name) => Boolean(git?.changed.some((c) => c.kind === kind && c.name === name))
}
