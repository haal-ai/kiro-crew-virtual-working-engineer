# Vendored source snapshot

This app includes the workflow skill tree, the authentication facade, and the
matching shared authentication modules under `vendor/`. They are runtime inputs;
the original source checkouts are optional development inputs.

The 18 November 2026 portability review changes this snapshot. It removes private
deployment identifiers from distributable content. It reads the Microsoft tenant
and private service URLs from deployment settings. It blocks new credential
acquisition when those settings are missing, before deleting saved credentials.
Cookie acquisition uses only each configured service host.

`source-provenance.json` records current packaged SHA256 values and byte sizes.
It also records each file's original upstream hash and whether this portability
review changed it. Full original machine paths and baseline source provenance
are retained in the private consolidation archive, outside the release.
Do not refresh the packaged hashes merely to hide an unexplained vendor edit.

Run `python3 scripts/verify_snapshot.py` after packaging. It checks the recorded
bytes and parses Python without executing authentication. To compare with private
source checkouts, provide `--check-sources --source-root vwe=/path/to/workflow
--source-root platform=/path/to/auth-source`. Reviewed portability patches can
make those source comparisons differ. This is expected and must be reviewed.

The vendored authentication and live-validation notes describe historical source
checks. Deployment identifiers have been removed. Those checks do not prove live
authentication or permissions for this release. No new live sign-in is part of
the offline portability checks.

No source license file was present in the supplied worktrees. Existing notices
remain. No credential, browser profile, account profile, downloaded document, or
runtime cache is included. The original worktrees remain separate.
