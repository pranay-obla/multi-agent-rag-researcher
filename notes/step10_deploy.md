# Step 10: Deployment design (2026-10-21)

## Decisions

| Choice | Decision |
|---|---|
| GCP project | a new project created from scratch, region us-west1 |
| API keys | Secret Manager (`--set-secrets`), read by a dedicated runtime service account |
| Min instances | 0 (cold start measured for evaluation.md) |
| Firestore | Native mode, `(default)` database in us-west1 |
| Chroma index | rebuilt fresh before building the image (old folder kept space from the deleted collection) |
| Durable state | `langgraph-checkpoint-firestore` 0.4.0 (`STATE_BACKEND=firestore`) |

Files: `Dockerfile`, `.dockerignore`, `.gcloudignore`, `scripts/gcp_setup.sh` (one-time, re-runnable),
`deploy.sh`, `requirements.txt` (runtime pins), `requirements-dev.txt`, `.env.example`.

## Review of langgraph-checkpoint-firestore 0.4.0 (read in full before use)

Single-maintainer package (MIT), ~590 lines, `FirestoreSaver(project_id, checkpoints_collection=...)`.

How it stores state: collection `checkpoints` → one document per session `"{thread_id}_{checkpoint_ns}"`
→ sub-collection `checkpoints` with one document per graph step (whole checkpoint, base64 of LangGraph's
serializer output, in one field) → sub-collection `writes` with one document per pending channel write.
The latest checkpoint is found by ordering on `checkpoint_id` (time-ordered UUIDs, automatic single-field index).

Fits our use:
- One namespace per session: worker agents are compiled with `checkpointer=False`, so no sub-graph checkpoints.
- Async methods run the synchronous Firestore client in a thread pool: fine at this scale.
- Uses the default Firestore database and Application Default Credentials (the service account on Cloud Run,
  `gcloud auth application-default login` locally).

Problems found and how they are handled:
1. **Prefix collision in `delete_thread`** (used by the Reset button): it deletes every session document whose
   name starts with `"{thread_id}_"`, so resetting `abc` would also delete `abc_x`. Fixed on our side: session IDs
   may no longer contain `_` (`SESSION_ID` in `src/api/app.py`, the page's ID generator, and a 422 test).
2. **1 MiB per checkpoint document** (base64 adds ~33%): the whole state of a session must stay under ~750 KB.
   Raw tool output is kept out of state, so this is hundreds of turns; acceptable for this project.
3. **Unbounded growth**: every graph step of every turn stays stored. Within the free tier (1 GiB) at this
   scale; `aprune(..., strategy="keep_latest")` exists if it ever matters.
4. **`delete_thread` lists every session document** to find the prefix: O(number of sessions) per reset; fine here.
5. Writes per turn ≈ one per graph step plus one per channel written by each node (estimate 30-40), inside the free
   20,000 writes/day.

## New-project gotcha handled in `scripts/gcp_setup.sh`

In new projects Cloud Build runs builds as the Compute Engine default service account, which doesn't always get the
Editor role (org policy `iam.automaticIamGrantsForDefaultServiceAccounts`). The setup script enables the Compute
Engine API and grants that account `roles/cloudbuild.builds.builder` (source download, logs, Artifact Registry push).
Source: docs.cloud.google.com/build/docs/cloud-build-service-account-updates.

## Later changes

- **Revisions:**
  - `00001`: the first deploy (2026-10-22).
  - `00002`: the restart test. A session written before it was read back through `/api/history`.
  - `00003` (2026-10-23 00:40 UTC): the prompt changes after the live check (`docs/evaluation.md` §4.4).
  - `00004` to `00006` (01:32-02:04 UTC): redeploys for the follow-up fixes, the
    planning rule for greetings and questions about the assistant and the research routing reason that says when
    gpt-6-luna takes over. Smoke run `20261022-185800`, on 00005, already shows both.
  - `00007` (02:43 UTC): the first revision built with `requirements.lock` as constraints. It added
    source chunks on citations, the history-restore and first-token fixes and the reworded long-context and summary
    routing reasons. Checked with smoke run `20261022-194555` (`docs/evaluation.md` §4.4).
  - The final deploy after 00007 (the current revision, from the 2026-10-24 review): brackets that hold several citations
    (`[arXiv:A, 2 Method, p.3; 4 Results, p.6]`) are split into separate citations, so each one links to its source
    chunk and gets its own chip, and web citations become links only for http(s) URLs. Found in a live check, where
    such a bracket showed in the citations panel as one entry with no source chunk. Checked after deploying with
    smoke run `20261026-021417`: greeting, Self-RAG and a paper not in the corpus were all answered without errors.
    The last one, which made four web calls, took 47 s to the first token (16-24 s in earlier runs).
- **Lock file:** the Dockerfile now installs `requirements.txt` with `requirements.lock` as constraints, pinning
  every transitive package at the version in the deployed image.
- **Cold start:** `min-instances` stays at 0. Measured time to the first answer token is 51.5 s cold vs 6.4 s warm
  (`docs/evaluation.md` §5.4), and the README warns visitors about the slow first load.
- **Tavily key:** the deployed service keeps the Tavily development key; the README notes its lower rate limits.
