# Workflow: branches, releases and tests

All work happens on `dev`. `main` holds every campus type and its templates. Each campus type has its own release branch, cut from `main`. Work only ever moves down the chart.

```
 short branches (guild-kind, fixes...)
            │  pushed, after scripts/check.sh passes here
            ▼
          dev          all three campus types are built here
            │  the owner says a story is ready: pull request, the check runs
            ▼
          main         every kind, template and guide
     ┌──────┼──────────────┐
     ▼      ▼              ▼
guild-prod  exchange-prod  hotel-prod     each a released campus line
     │      │              │
     ▼      ▼              ▼
 guilds and  exchanges,    hotels, such as
 offices     forums,       First Light
             workshops
```

| Branch | What it is | Moves when |
| --- | --- | --- |
| short branches | one piece of work | you start it, from `dev` |
| `dev` | where all three types are worked on | work is pushed to it once `scripts/check.sh` passes locally; no pull request needed |
| `main` | every kind, template and guide, tested | the owner says a big enough story is ready, and merges `dev` by pull request |
| `guild-prod` | the released guild and office | the owner releases: moved to a commit on `main` |
| `exchange-prod` | the released exchange, forum and workshop | the owner releases |
| `hotel-prod` | the released hotel | the owner releases |

A `-prod` branch only ever moves forward to a commit `main` already has. Nothing is committed to it directly, and it is never force-pushed.

## Your own campus

A campus you run, such as Golden Star River Guild, lives in a repository of its own, private if you like. It pins a release of the matching `-prod` branch and keeps its own settings, map, assets and kept files. Its config never comes into null-campus, so a release here carries no one's own place. How to set one up: [guides/](guides/README.md).

## Tests

The check (`scripts/check.sh`: lint and tests, and the window's build) runs on GitHub only on the way into `main`: on a pull request into `main` and when `main` moves, each job with a time limit. It can also be run by hand from the Actions tab. Pushes to `dev`, short branches and `-prod` branches run nothing, because a release moves to a commit `main` already passed. Merge `dev` into `main` by pull request, so the check runs before it.

`dev` has no CI, because many agents push to it and every run costs. Run `scripts/check.sh` on your own machine before you push to `dev`; it takes under a minute. Not taken: a check on every push to `dev`, or pull requests into it.

A test earns its place by proving a rule someone could break: it is named after what it proves, and it fails when the rule does. Not taken: the same thing tested again in another layer or on another branch.
