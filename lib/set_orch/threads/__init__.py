"""The thread ledger — work that was asked for and never finished, collected by script.

OpenSpec change: thread-ledger-collect. This package holds the ledger (one record per
thread, one file per project under the user's local state directory), the six script
sources that collect findings (open OpenSpec changes, handoff files, fleet closing
records, requests between projects, ended work mandates, cut-off sessions), the shared transcript reader,
and the `set-threads` command. Nothing here calls a model, runs a hook or writes into
a project's tree.
"""
