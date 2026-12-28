# Timeline: project start to beating 20,000

The agent first beat the cabinet's 20,000 high score about **24 minutes** after the project
folder was created. The first commit came 50 minutes after that first win.

All times are local (EDT, UTC-4), 16–17 October 2026.

| Time | Milestone | Minutes since folder created | Source |
|---|---|---|---|
| 23:12:40 | Project folder created | 0 | birth time of the repo root |
| 23:21:01 | First code file, `spike/discover.lua` | 8 | file birth time |
| 23:36:39 | First game over 20,000: `dodger`, seed 1000, scored 39,400 | 24 | modification time of its `summary.json` |
| 23:42:38 | `git init` | 30 | birth time of `.git` |
| 23:58:25 | 100-seed evaluation behind the 93% figure finished | 46 | modification time of `runs/eval-dodger-smooth/` |
| 00:27:00 | First commit | 74 | git author date |

## How far to trust it

Every time except the first commit's comes from the file system of the machine the work was
done on. Git does not record these times, so a clone cannot verify them, and copying or
rewriting the files can change them. The `runs/` paths named here are local run output.

The timeline starts at folder creation. It says nothing about any planning done before then.

## Commands used

Run from the repo root on macOS, on the original machine:

```bash
stat -f '%SB  %N' -t '%F %T' . spike/discover.lua .git
stat -f '%Sm  %N' -t '%F %T' runs/eval-ladder-1/dodger/seed-1000/summary.json runs/eval-dodger-smooth
grep -E '"(score|beat_cabinet)"' runs/eval-ladder-1/dodger/seed-1000/summary.json
git log --reverse --format='%ad  %h  %s' --date=iso
```

These were recorded on 28 December 2026.
