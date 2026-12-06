---
name: md-diff
description: Use when the user wants to review only the Markdown (docs) changes of a branch or pull request, e.g. "md diff", "docs-only diff", "show me the .md changes of the PR". Builds one HTML page of the .md diffs with a file list and per-file Viewed checkboxes, and publishes it as a claude.ai artifact.
---

# Markdown-only diff page

GitHub's Files changed view has no reliable way to show only `.md` files, so
this builds a page that does. `md_diff.py` (beside this file) writes it from
`git diff BASE...HEAD -- '*.md'`: the same branch, base and arguments always
give the same bytes.

## Steps

1. Fetch the base, and find the branch's PR (number, title, URL):

   ```bash
   git fetch -q origin main
   gh api "repos/OWNER/REPO/pulls?head=OWNER:$(git branch --show-current)&state=open" \
     --jq '.[0] | "\(.number)\t\(.title)\t\(.html_url)"'
   ```

2. Write the page. `.md-diff/` is a scratch folder: add `.md-diff/` to
   `.git/info/exclude` if it is not there, and never commit it.

   ```bash
   uv run python .claude/skills/md-diff/md_diff.py \
     --pr NUMBER --pr-title "TITLE" --pr-url URL --out .md-diff/index.html
   ```

   `--base` defaults to `origin/main`.

3. Publish it with the claude-artifacts `publish_files` tool, the file
   `.md-diff/index.html` served as `index.html`:
   - first time: title `PR NUMBER docs diff`, icon `document`;
   - again for the same PR (after new commits): pass the artifact's `slug`
     and its live `base_version`, so the link stays the same.

4. Reply with the link and one line: file count and +/− lines.

## How the page behaves

- File list first (user guide, then architecture, then the rest), then one
  section per file with old and new line numbers.
- **Viewed** collapses a file, ticks it in the list and scrolls to the next.
  Ticks live in the viewer's browser (`localStorage`, one key per PR). A tick
  is tied to that file's diff, so a new commit clears only the files it
  changed.
- The page is a snapshot of HEAD when it was built: rebuild and republish
  after new commits.
