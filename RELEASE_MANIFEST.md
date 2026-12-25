# Public release manifest

The release source consists of Git-tracked application code under `agent/`, `backend/` and `frontend/`, regression tests, requirements and lockfiles, the launcher scripts, project documentation, the safe environment example, and labeled illustrative images in `docs/assets/`.

Excluded from a source export are `data/` and its owner archives, databases, model artifacts, evaluations, credentials, runtime state, and measured screenshots. Also excluded are local package installations, builds, logs, personal exports and browser artifacts. Never add these paths with Git's forced-add option.

Before publication, select a project license with the owner, review the exported file listing and the intended image set, and get explicit publication approval. To generate a source-only archive without repository history, run `git archive --format=zip --output=trion-ai-source.zip v1.0.0` locally after confirming the chosen tag. Keep the archive outside the checkout or under an ignored local directory. Source-safe files and a local tag do not imply permission to upload anything.

Full-history publication requires review of historical workspace path references and existing Git author metadata. The source-only archive omits both prior revisions and Git metadata. The release working tree replaces the machine-specific checkout path with a portable command. The remaining user-looking path is a fictional process-name fixture used by a regression test.


## Internal preview artifacts

The local release directory contains the versioned Windows portable and source ZIPs plus their generated JSON manifest and SHA-256 files. The portable archive uses the packaging allowlist. The source ZIP is exported from the final commit and excludes Git history. Build caches, raw telemetry, private archives, logs, owner configuration, recordings and real provider secrets stay outside both archives.

The Day 26 history scan found no matches to the credential patterns it checked. Historical workstation path references and non-placeholder author metadata still require owner review before full-history publication. Keep the license decision and external distribution pending.
