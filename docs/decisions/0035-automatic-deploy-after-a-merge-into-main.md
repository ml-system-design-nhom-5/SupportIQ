# ADR-0035: Automatic deploy after a merge into `main`

- **Status:** Accepted
- **Date:** 2026-11-29
- **Deciders:** Project lead
- **Related:** [ADR-0016](0016-hosting-on-free-tiers.md) (`backend` on Render; Migrations and one-off commands; Secrets), [ADR-0030](0030-release-archives-and-the-modal-function-of-ai-service.md), [repository checks, Workflow convention](../guides/repository-checks.md#workflow-convention), [deploy guide](../../deploy/README.md)

## Context

- A deploy runs by hand: the project lead starts `deploy.yml` with `workflow_dispatch`, and it migrates, then calls the Render deploy hook ([ADR-0016, Migrations and one-off commands](0016-hosting-on-free-tiers.md#migrations-and-one-off-commands), items 3 and 4).
- Since 2026-11-29, the Render service builds from this repository through the Render GitHub App, so its Auto-Deploy can be set to "After CI Checks Pass", which deploys a commit only after all of its CI checks pass ([Render: Deploys](https://render.com/docs/deploys)).
- The Pages project deploys `main` on its own, with preview deployments off, as the project lead checked on 2026-11-29 ([deploy guide, Cloudflare Pages settings](../../deploy/README.md#cloudflare-pages-settings)). No push to `main` has happened since the project was created.
- The free plan of Render has no pre-deploy command ([Render: Deploys](https://render.com/docs/deploys)), so the migration must end in CI before Render deploys ([ADR-0016, Migrations and one-off commands](0016-hosting-on-free-tiers.md#migrations-and-one-off-commands), item 2).

## Decision drivers

1. Safety: the migration ends before Render deploys, and only jobs on `main` read the owner URL ([SEC-09](../rules/security-and-privacy.md#secrets)).
2. Less manual work: a merge deploys with no manual step, and the review of the PR is the approval ([WF-15](../rules/workflow.md#reviews)).
3. Platform features: the deploy features of Render and Pages, with no hook secret.

## Considered options

1. No change: the project lead deploys by hand.
2. `deploy.yml` runs on a push to `main`, migrates, then calls the deploy hooks of Render and Pages.
3. `deploy.yml` runs on a push to `main` and only migrates. Render and Pages deploy with their own auto-deploy after the checks.

## Decision

We will use option 3.

```mermaid
sequenceDiagram
    participant GH as GitHub Actions
    participant DB as Supabase PostgreSQL
    participant R as Render
    participant P as Cloudflare Pages
    Note over GH,P: A merge pushes a commit to main
    P->>P: Build and publish the commit
    GH->>GH: Run every check of the commit
    GH->>DB: deploy-migrate, after the checks of deploy.yml pass
    alt A check or the migration fails
        R->>R: No deploy. The running release keeps serving
    else Every check passed, deploy-migrate included
        R->>R: Build and deploy the commit
        alt The build or the start fails
            R->>R: The previous deploy keeps serving
        end
    end
```

1. `deploy.yml` runs on a push to `main` and on `workflow_dispatch`: the checks of `backend`, then `deploy-migrate`. It calls no deploy hook.
2. The owner URL is the secret `DEPLOY_DATABASE_URL_OWNER` of the GitHub environment `production`, limited to `main`, with no required reviewer. The repository secrets `DEPLOY_DATABASE_URL_OWNER` and `RENDER_DEPLOY_HOOK_URL` are deleted, and the Render deploy hook URL is made invalid.
3. Render uses Auto-Deploy "After CI Checks Pass", so it deploys a commit only when every check, `deploy-migrate` included, passed.
4. Pages deploys `main` on its own, with preview deployments off. `frontend` can run a commit a few minutes before `backend` does.
5. The build version comes from `RENDER_GIT_COMMIT` through the Docker Command of the Render service, so `BACKEND_BUILD_VERSION` is no longer entered by hand. The [deploy guide](../../deploy/README.md#render-settings) holds the full command.
6. PRs are merged into `main` one at a time: the next merge waits until Render has deployed the previous one, or a check of it failed.
7. `ai-service` stays deployed by hand on Modal ([ADR-0030](0030-release-archives-and-the-modal-function-of-ai-service.md#the-modal-function)).

This replaces these passages of ADR-0016, and the rest of ADR-0016 still holds:

- `backend` on Render, statement 2, and Migrations and one-off commands, items 3 and 4: statements 1 to 3.
- Secrets: `DATABASE_URL_OWNER` lives in the environment `production`, and the row of the deploy hook URL is removed.
- Overview: the deploy hook in both diagrams becomes the diagram above.
- Consequences, Negative, the last item, and in Validation the words "before it calls the deploy hook": statements 2 and 3.

## Consequences

### Positive

- A merge deploys `backend` and `frontend` with no manual step, and Render runs only a commit whose checks and migration passed.
- No hook secret exists in GitHub, the owner URL reaches only `deploy-migrate` on `main`, and the Versions page names the commit that Render runs.

### Negative

- `frontend` can run a commit before `backend` does, while the checks and the migration run, and it keeps that commit when a check fails.
- A failed check of any workflow, also one that touches neither `backend` nor its database, holds the Render deploy back.
- A rollback in the Render dashboard turns auto-deploy off until the project lead turns it on again.

## Pros and cons of the options

### No change

- Good, because the project lead decides when each deploy runs.
- Bad, because each merge needs manual steps.

### Hooks from the workflow

- Good, because `frontend` can wait for `backend`.
- Bad, because it keeps hook secrets, and a Pages hook builds the tip of its branch, not one commit.

### Auto-deploy of the platforms after the checks

- Good, because Render deploys only after the migration, with no hook secret.
- Bad, because `frontend` does not wait for `backend`.

## Validation

- At the first merge after this decision, Render's events show the deploy starting after `deploy-migrate` ended, the Versions page names the merge commit, and Pages shows a production deployment of that commit.
- If Render starts the deploy before `deploy-migrate` ends, the project lead sets Auto-Deploy to Off at once, deploys by hand until a new decision, and writes a new ADR.

## Open questions

- Does Render wait for a check that has not started yet, such as `deploy-migrate` while it waits for the jobs that it needs? The first merge after this decision answers it.
