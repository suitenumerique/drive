---
name: drive-scope-contribution
description: Scope a contribution to La Suite Drive before any code is written. Use when a contributor asks what to work on, whether an idea or issue fits the project, how big a change is, how to split it, or to plan a pull request. Checks for existing issues and PRs, routes translations, editor bugs, design and security reports to the right place, says when maintainers must agree first, maps the change to the code and its risks, splits it into small PRs, and drafts a short scope note to post on the issue. Writes no code.
---

# Scope a Drive contribution

The goal is a contribution maintainers want, sized so they can review it, and that the contributor can explain. A good scope prevents the PR that is closed because nobody asked for it, overlaps another one, or is too big to review.

Stay in planning mode: do not edit code, even if the change looks small.

## 1. Understand the request

Restate in one or two sentences what the contributor wants to change and why (the user problem, not the solution). If you cannot, ask one question.

Then classify it:

| kind                                                                        | where it goes                                                                                                          |
| --------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------- |
| security issue, or how to exploit one                                       | never public: stop and point to `SECURITY.md`                                                                          |
| question                                                                    | not an issue: the Matrix channel of `CONTRIBUTING.md`                                                                  |
| translation fix                                                             | a small PR on `translations.json` (frontend) or the `.po` catalogs (backend), see `CONTRIBUTING.md`; no scoping needed |
| new language                                                                | the product manager first, see `CONTRIBUTING.md`                                                                       |
| office editor behaviour, reproducible in OnlyOffice or Collabora themselves | upstream, as `CONTRIBUTING.md` says, not Drive                                                                         |
| UI change without a design                                                  | needs the designer (`✏️ Needs design` label), see `CONTRIBUTING.md`                                                    |
| bug, small enhancement                                                      | continue                                                                                                               |
| new feature, or a significant change                                        | continue, but section 3 applies                                                                                        |
| refactoring, tech debt                                                      | continue; it needs a maintainer's agreement as much as a feature                                                       |

If the request goes elsewhere, say where and why, and stop.

## 2. Look for what already exists

Search issues and PRs, open and closed, before planning anything:

```bash
gh issue list -R suitenumerique/drive --state all --search "<keywords>" --limit 15
gh pr list -R suitenumerique/drive --state all --search "<keywords>" --limit 15
```

* An **open PR** on the same thing: point the contributor to it (review, test, help) rather than starting a competing one.
* A **closed issue or PR**: read why it was closed. A refusal is an answer.
* An **open issue**: read its comments, labels and assignees. If someone is assigned or has said they are on it, the contributor asks on the issue before starting.
* The public roadmap is linked from `README.md`. If you cannot open it, ask the contributor to check it, and do not guess what it says.

No issue at all: the contribution starts with one. Use the `drive-create-issue` skill once the scope below is clear.

## 3. Decide whether maintainers must agree first

`CONTRIBUTING.md` asks to reach out to the product manager before working on a
feature, and to ping them before taking on a significant one: that is the rule.
The list below is not a rule of its own, it only helps recognise a significant
change. Recommend asking on the issue before any code when the change matches
it:

* **Product changes**: mention the product manager (@lterm, see the
  maintainers table of `CONTRIBUTING.md`):
  * is a new feature or changes how users work;
  * changes the UI without an existing design;
  * changes the behaviour of sharing or link reach;
  * changes the behaviour of entitlements and quotas.
* **Technical changes**: ask the maintainers:
  * changes the behaviour of permissions, roles inherited along the tree or
    restricted folders: always, even for a local bug fix;
  * changes the behaviour of uploads, downloads, storage (S3, `media-auth`),
    malware detection, or the trash and deletion;
  * changes the behaviour of WOPI (Collabora, OnlyOffice), search, or the
    resource server for other applications;
  * changes the API contract (the OpenAPI schema pinned by
    `core/tests/swagger/`) or the public API of the file picker SDK
    (`src/frontend/packages/sdk/`);
  * needs a migration, a new setting, or a change to deployment (Helm);
  * is a refactoring, or changes shared components used across the app.

A local bug fix that changes none of these behaviours needs no such agreement,
but still waits for a maintainer to assign the issue, as `CONTRIBUTING.md` asks.
When in doubt, recommend asking: a question costs a day, an unwanted PR costs much more on both sides. `CONTRIBUTING.md` also warns that back-end contributions are harder to get merged and asks to discuss them with the maintainers first: say so when the change lands there.

## 4. Map the change to the code

Find where the change lands, reading only what you need (grep for the symbol, read the range). Name:

* the areas touched: backend (`core`, `wopi`), frontend, SDK, E2E tests, emails, Helm;
* the skills the work will need (`drive-backend-django`, `drive-frontend`, `drive-e2e-test`, `drive-accessibility-review`);
* the risks, from `AGENTS.md` and those skills;
* the tests that should prove it works.

Only state what you verified in the code. Mark the rest as an open question.

## 5. Size and split

One PR should do one thing and be reviewable in one sitting, as one commit holds one concern in `CONTRIBUTING.md`. Split when the change:

* touches both backend and frontend in ways that can ship separately (backend first, behind a safe default, then the frontend);
* mixes a refactoring with a behaviour change;
* contains a migration and the code that uses it in a way that is not safe for a rolling deployment;
* fixes several unrelated things.

For a change split in several PRs, list them in the scope note. They share the parent issue, with no sub-issue per PR by default: each PR links to it with `Part of #<n>`. Each PR must leave `main` working on its own. Propose the smallest first PR that is useful by itself.

## 6. Check the contributor can own it

`CONTRIBUTING.md` requires that contributors understand and can explain the code they submit, and the PR checklist asks whether they can walk a maintainer through it. Say plainly which parts look hard for this contributor and, if needed, propose a smaller or different first contribution: a test, a bug fix, a translation, documentation, a well-written issue.

## 7. Write the scope note

Produce a short note, in English, to post as a comment on the issue: the issue is where maintainers discuss a contribution, so do not send it elsewhere. It also tells others that the contributor is taking the subject.

```markdown
I'd like to work on this.
**Goal**: <the user problem, one line>
**Proposed change**: <what will change, one or two lines>
**Out of scope**: <what this will not do>
**Plan**: <PR 1: … / PR 2: …, or "a single PR">
**Areas and risks**: <backend/frontend/…; permissions, storage, WOPI, … if any>
**Tests**: <what will prove it works>
**Questions for maintainers**: <only the ones that block>
<if the contributor uses AI for it> I am using AI assistance for this contribution.
```

Keep it under ~12 lines. No headings beyond these, no filler.

For a local bug fix that needs no agreement (section 3), two lines are
enough: "I'd like to work on this: <the fix, one line>." and, if it applies,
the AI line.

## 8. Confirm, then stop

Commenting on an issue is public. Show the note to the contributor and post it only once they agree, with `gh issue comment <n> -R suitenumerique/drive --body-file <file>` (the file in a scratch directory, not the repository).

Then stop. End with what should happen next (wait for the maintainers' answer and for the assignment, then start PR 1) and which skill to use for it. Do not start coding in the same step.
