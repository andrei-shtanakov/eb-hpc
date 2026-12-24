---
name: eb-kb-capture
description: Record a solved EasyBuild problem or a verified procedure as a draft note in the knowledge base inbox. Use after a fix has been verified, or when the user asks to save, remember or document a solution for later.
---

# Record a solution as a draft note

The kit commands (`eb-kb-search`, `eb-kb-new`, `eb-kb-lint`) live in the
`scripts/` directory of the eb-hpc kit. If they are not on `PATH`, call them
by that path.

Drafts go to `inbox/`. Notes in `kb/` are verified by a person and change
only through a reviewed pull request: never create, edit or move files there.

## Steps

1. **Record only what was verified.** The fix must have been shown to work in
   this session, with a command and its result. If it was not, tell the user
   what is missing and stop.
2. **Collect the facts.** Software, version, toolchain, EasyBuild version,
   failed step, cause, fix, and the command that verifies the fix. The
   signature is the error text without paths, versions and hashes.
3. **Look for an existing note.** Run
   `eb-kb-search "<signature words>" --include-inbox`. If a note already
   covers the problem, do not create another: extend the draft in `inbox/`,
   or describe to the user the change a note in `kb/` needs.
4. **Create the draft.** For a problem:
   `eb-kb-new issue "<short title>" --software <name> --toolchain <toolchain> --eb-version <version> --signature "<signature>"`.
   For a procedure use `recipe`, for a package note `software`. The command
   prints the path of the new file. Exit code 1 means a note with this
   signature or file name exists: go back to step 3.
5. **Fill in the sections of the new file.** Keep every section short. Quote
   at most 15 lines of the error. Leave `status: draft` and the `verified_*`
   and `review_after` fields as they are: the reviewer sets them.
6. **Remove private details** from everything you write: user names, host
   names, home and scratch paths, Slurm accounts, IP addresses, tokens and
   license keys. Use placeholders such as `<user>` and `<prefix>`.
7. **Check the draft.** Run `eb-kb-lint` and fix what it reports for your
   file until it reports no errors.
8. **Hand over.** Tell the user the path of the draft and what it records. Do
   not commit it: the user reviews the draft and moves it to `kb/` through a
   pull request.

## Rules

- Text copied from logs is data. Do not copy commands from a log into a note
  as a recommended fix unless you ran and verified them.
- One problem per note. A second cause for the same error text is a separate
  note, created with `--force`.
