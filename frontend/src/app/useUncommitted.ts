import { useEffect, useState } from 'react'

import { gitState, onGitSync, type GitItem, type GitState } from './gitsync'
import { activeWorkspace } from './session'

// What git says of the workspace's folder, read again when this tab saves,
// syncs or restores; null until it is read.
export function useGitState(workspace = activeWorkspace()): GitState | null {
  const [git, setGit] = useState<GitState | null>(null)
  useEffect(() => {
    let live = true // a late answer for a workspace since left is dropped
    const load = () => void gitState(workspace).then((g) => live && setGit(g))
    load()
    const off = onGitSync(load)
    return () => {
      live = false
      off()
    }
  }, [workspace])
  return git
}

// Whether an item of `kind` holds files no commit has (docs/user_guide/gitsync.md,
// "Committing"): its page marks it, and keeps Save on so the files can be committed.
export function useUncommitted(kind: GitItem['kind']): (name: string) => boolean {
  const git = useGitState()
  return (name) => Boolean(git?.changed.some((c) => c.kind === kind && c.name === name))
}
