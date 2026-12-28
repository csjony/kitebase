---
title: Deploying to production
---
# Deploying to production

We deploy the API and the web app from `main` several times a day. Every merge to `main` builds
an image, runs the test suite and deploys to staging automatically.

## Promoting to production

Production deploys go out through the deploy pipeline, never from a laptop. Open the pipeline run
for the commit on staging and press **Promote**. The pipeline rolls the new version out to 10% of
pods, watches the error rate and p95 latency for ten minutes, then finishes the rollout.

Do not deploy after 16:00 on Fridays or during a declared incident unless the incident commander
asks for the fix.

## Rolling back

If the canary shows errors, the pipeline stops and reverts on its own. To revert a finished
deploy, run **Redeploy previous** on the last good pipeline run. It takes about four minutes.
Reverting the code is not enough when a migration has run: read the migrations guide first.

## Who can deploy

Any engineer who has finished onboarding can promote to production. Changes to billing need a
second approval from someone on the payments team.
