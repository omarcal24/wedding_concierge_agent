# Deployment: Cloud Run + a managed PostgreSQL

One small setup that fits this app: the container on **Google Cloud Run** (it can scale to
zero) and PostgreSQL from any managed provider, such as Neon or Cloud SQL. Any host that
runs a container and a PostgreSQL database works. Check current pricing before you start.

The app is stateless and receives Telegram updates by webhook, so nothing depends on a
developer machine once it is deployed.

## 0. Prerequisites

- A Google Cloud project with billing enabled, and the `gcloud` CLI signed in.
- A PostgreSQL database, in a region close to the app.
- Your wedding folder ready and passing the checks in [ADAPT.md](ADAPT.md).

```bash
export PROJECT_ID=your-project
export REGION=europe-west1
gcloud config set project $PROJECT_ID
gcloud services enable run.googleapis.com secretmanager.googleapis.com \
  artifactregistry.googleapis.com cloudbuild.googleapis.com
```

## 1. Database

Convert your provider's connection string to the driver used here and require TLS:

```text
postgresql+psycopg://USER:PASSWORD@HOST/DBNAME?sslmode=require
```

From your machine, create the schema and load your wedding:

```bash
export DATABASE_URL='postgresql+psycopg://...?sslmode=require'
export WEDDING_DIR=weddings/yours
alembic upgrade head
python -m backend.app.db.seed
```

Run the seed again whenever you change the wedding files. It replaces curated content only:
guests, conversations, call history and the allowed users are kept.

## 2. Secrets

Never commit secrets. Put them in an env file outside the repository and upload them:

```bash
GCP_PROJECT_ID=$PROJECT_ID scripts/upload_secrets.sh /path/to/your-production.env
```

Generate `TELEGRAM_WEBHOOK_SECRET` (and `VOICE_WEBHOOK_SECRET`, if used) with
`openssl rand -hex 32`. Then let the Cloud Run runtime account read them:

```bash
PROJECT_NUMBER=$(gcloud projects describe $PROJECT_ID --format='value(projectNumber)')
gcloud projects add-iam-policy-binding $PROJECT_ID \
  --member="serviceAccount:${PROJECT_NUMBER}-compute@developer.gserviceaccount.com" \
  --role="roles/secretmanager.secretAccessor"
```

## 3. Deploy

The image is built from the repository `Dockerfile`, with your wedding folder inside it.
`.gcloudignore` makes sure the folder is uploaded even though git ignores it.

```bash
gcloud run deploy wedding-concierge \
  --source . \
  --region $REGION \
  --allow-unauthenticated \
  --min-instances=0 \
  --max-instances=3 \
  --memory=512Mi \
  --set-env-vars=APP_ENV=production,WEDDING_DIR=weddings/yours,CALLS_ENABLED=false \
  --set-secrets=DATABASE_URL=DATABASE_URL:latest,TELEGRAM_BOT_TOKEN=TELEGRAM_BOT_TOKEN:latest,TELEGRAM_WEBHOOK_SECRET=TELEGRAM_WEBHOOK_SECRET:latest
```

Add the variables and secrets for each optional integration you use; their names are in
`.env.example`.

`--allow-unauthenticated` is required so Telegram can reach the webhook. Always set
`TELEGRAM_WEBHOOK_SECRET`: the app only checks the header when the variable is set.

```bash
URL=$(gcloud run services describe wedding-concierge --region $REGION --format='value(status.url)')
curl "$URL/health"
```

## 4. Point Telegram at the service

```bash
export TELEGRAM_BOT_TOKEN=your-token
export TELEGRAM_WEBHOOK_SECRET=your-secret

curl -sS "https://api.telegram.org/bot${TELEGRAM_BOT_TOKEN}/setWebhook" \
  -H "Content-Type: application/json" \
  -d "{\"url\":\"${URL}/telegram/webhook\",\"secret_token\":\"${TELEGRAM_WEBHOOK_SECRET}\"}"

curl -sS "https://api.telegram.org/bot${TELEGRAM_BOT_TOKEN}/getWebhookInfo"
```

A bot has one webhook. Use a separate test bot for local development, with its own token,
secret and database, so testing never takes guests off the live service.

## 5. Before inviting guests

- Set a budget alert on the billing account.
- Keep the daily limits for paid providers, and set quotas in their consoles too.
- Keep `CALLS_ENABLED=false`: no voice provider is included.
- Read [PRIVACY.md](PRIVACY.md) and tell your guests what the bot stores.

## Guests

Access is read from the `allowed_users` table on every message, so adding a guest needs no
deployment. A guest who is not allowed can send `/id` to the bot to get their own Telegram
ID and pass it to you:

```bash
python -m backend.app.db.whitelist_cli add 000000000 --label "Name"
python -m backend.app.db.whitelist_cli list
python -m backend.app.db.whitelist_cli remove 000000000
```

`remove` deactivates and can be reversed with `add`. Run these from a trusted machine: the
command has full access to the database in `DATABASE_URL`.

## Updating and rolling back

Redeploy with the same `gcloud run deploy` command. If the schema changed, run
`alembic upgrade head` first. To roll back:

```bash
gcloud run revisions list --service wedding-concierge --region $REGION
gcloud run services update-traffic wedding-concierge --region $REGION \
  --to-revisions=REVISION_NAME=100
```

Rolling back does not undo migrations, so keep them backward compatible. Traffic stays
pinned until you run `update-traffic` with `--to-latest`.

## After the wedding

Remove the webhook (`deleteWebhook`), then delete the service, its secrets, the built
images and the database. Deleting the database removes all guest data held by the app;
see [PRIVACY.md](PRIVACY.md) for copies held by outside services.
