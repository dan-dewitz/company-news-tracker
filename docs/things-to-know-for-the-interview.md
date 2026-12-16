# Things to know for the interview

Each topic has the questions I might get and the answer I should give.

---

## 1. Git working trees, worktrees, GitHub and running several sessions at once

### Two words that sound alike

- **Working tree** (or working directory): the files on disk in one checkout, the ones I edit. "Commit the
  working tree changes" means: take what I changed in those files and record it as a commit.
- **Worktree** (`git worktree`): a *second (or third…) checkout* of the same repository, in its own folder, on its
  own branch. All worktrees share one `.git` history, so a commit made in one is visible from the others right away.

Don't mix them up in the interview. "Working tree" is about *what's changed*. "Worktree" is about *having more
than one checkout*.

### The three places a change can be

| Where | What it is | How it gets there |
|---|---|---|
| Working tree | Edited files on disk | I edit a file |
| Index (staging area) | What will go into the next commit | `git add <file>` |
| Commit (history) | A saved snapshot with a message | `git commit` |

`git status --short` shows the state: ` M` = modified but not staged, `M ` = staged, `??` = untracked (new file
git doesn't know yet; it needs `git add` before it can be committed).

**Q: What does "commit the working tree changes" involve?**
A: Look at `git status` and `git diff` first, so I know what I'm committing. Stage the files that belong to this
change by name (`git add path/one path/two`), rather than `git add -A`, so a stray `.env`, a large data file or
unrelated edits don't sneak in. Then commit with a clear message, and check with `git status` that the tree is
clean afterwards.

**Q: What makes a sensible commit message?**
A: One logical change per commit. A short subject line in the imperative ("Keep tests out of the pipeline log"),
about 50–72 characters. A blank line, then a body that says *why*, not just what (the diff already shows what).
Example from this project: `8d5eecc Keep tests out of logs/pipeline.log; mark relevance before call 1 solved`.

**Q: What if I want to throw changes away instead?**
A: `git restore <file>` puts a tracked file back to its last commit. For a new untracked file, delete it. Both
are permanent for uncommitted work, so look at the diff first. (In this project I dropped an unused
`load_articles` function this way.)

### Branches and GitHub

- `main` is the version everyone trusts. New work happens on a **branch** (`git switch -c feature-name`).
- Commit on the branch, `git push -u origin feature-name`, then open a **pull request (PR)** on GitHub.
- The PR is where **review** and **CI** (automated tests on GitHub Actions) happen before anything reaches `main`.
- Merging: **squash** (the whole branch becomes one commit on main, tidy history), **merge commit** (keeps every
  commit plus a merge point), or **rebase** (replays commits on top of main, straight line). Teams usually choose
  one; squash is common for feature branches.
- Protect `main`: no direct pushes, PR review and passing CI required.
- Keep branches short-lived. The longer a branch lives, the more it drifts from `main` and the harder the merge.

**Q: Where is this project on that?**
A: All the work is on the `dedupe-call-summaries` branch, which is about 30 commits ahead of `main` and not merged
yet. That's longer-lived than ideal; the next step is a PR to `main`.

### Worktrees in practice

```bash
git worktree add ../felix-keynes-eval -b keynes-eval   # new folder, new branch, same repo
git worktree list                                      # see all checkouts
git worktree remove ../felix-keynes-eval               # clean up when done
```

- One branch can be checked out in **only one** worktree at a time. Git refuses a second.
- **Gitignored files are not copied.** A new worktree has no `data/`, no `.venv/`, no `.env`. In this project
  that matters a lot: `data/raw/` exists only in the main checkout and can't be rebuilt. A worktree has to point
  at the real data folder (or work without it), never copy or move it.
- Cheaper than a second `git clone`: no second copy of history, and commits are shared instantly.

**Q: Why use worktrees instead of just switching branches?**
A: Switching branches changes the files under everything that's running (a dev server, a test run, another
person or agent editing). A worktree gives each line of work its own folder, so two things can happen at once
without stepping on each other, and I never have to stash half-done work.

### Several Claude Code sessions (or agents) on one codebase

The core rule: **two writers must never edit the same folder at the same time.**

- If two sessions share one working tree, they see each other's half-finished edits, one can overwrite the
  other's file, and a commit from one can sweep up the other's changes. Nothing warns you.
- So: **each session that writes code gets its own worktree and branch.** Each ends in its own commit/PR, and
  they come together through merges (or PRs on GitHub), where conflicts show up clearly instead of silently.
- **Read-only sessions** (research, review, answering questions) can safely share a folder.
- Split work so sessions touch **different files**. Parallel sessions on the same file just move the conflict to
  merge time.
- Things that aren't files are shared too, and worktrees don't protect them:
  - **The database:** DuckDB allows one writer. Two sessions running `tracker.pipeline` at once means one fails
    with "in use".
  - **API budgets:** NewsData credits and Anthropic spend are shared across every session.
  - **Ports:** two dev servers (e.g. two Streamlit apps) can't both use 8501.
  - **Logs and data folders** outside the repo or gitignored.
- A session's report that it's done is a claim, not proof. Check its branch or diff, and run the tests after
  merging, since each piece passed alone but the combination is untested.

**Q: How would you have several AI agents build features in parallel safely?**
A: Give each an independent task that touches its own files, in its own worktree on its own branch. Keep shared
resources (database writes, paid API calls, ports) to one agent at a time or give each its own copy. Merge the
branches one by one through PRs, run the full test suite after each merge, and review each diff myself before it
reaches `main`.

### Best practices, short list

1. Check `git status` / `git diff` before every commit.
2. Stage files by name; never commit secrets or data (`.gitignore` them).
3. One logical change per commit; subject says what, body says why.
4. Work on branches, merge through PRs with review and CI; keep `main` protected and working.
5. Keep branches short-lived; merge or rebase from `main` often.
6. One writer per working tree: parallel work goes in separate worktrees.
7. Remember what worktrees *don't* isolate: databases, API budgets, ports, gitignored data.
8. Test the combination after merging, not just each piece alone.
