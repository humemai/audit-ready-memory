# Hosting

How to run the demo on a server, with Google sign-in, so that other people can use it. The
worked example is the public demo at <https://memory.humem.ai>. The same steps work on any
container host that gives you a persistent disk and HTTPS.

To run it only for yourself, on your own machine, you need none of this: see
[Installation](../getting-started/installation.md#run-the-demo-with-docker).

## What the server runs

One container, from the `Dockerfile` in this repository or from the published image
`ghcr.io/humemai/audit-ready-memory`. It needs:

- **A persistent disk at `/data`.** Every account's memory is stored there. Without a disk, a
  restart loses everything.
- **One copy of the app.** A memory allows one writer, so two copies must never share the disk.
- **HTTPS in front of it.** Google sends people back to an `https://` address after they sign
  in.
- **The sign-in variables.** Without them the container refuses to start, so a server that is
  missing its settings never comes up open to everyone. Never set `ARM_DEMO_LOCAL` on a server.

The app serves on port 8501, or on `PORT` if the host sets it. Its health check is
`/_stcore/health`.

## memory.humem.ai, step by step

### 1. The container on Railway

The demo runs on [Railway](https://railway.com/):

- The Hobby plan, in the EU West (Amsterdam) region, with one replica.
- A volume mounted at `/data`.
- Railway builds the image from the `Dockerfile` itself. [`railway.json`](https://github.com/humemai/audit-ready-memory/blob/main/railway.json)
  in this repository sets the build, the health check, one replica, and a restart on failure.
- It deploys every commit on `main`, after the GitHub checks pass. A merge is a deploy.

It costs about USD 5 a month on that plan.

On another host, run the published image with the same settings: a disk at `/data`, one
copy, a restart on failure, and the health check above.

### 2. The address

`memory.humem.ai` is a CNAME record at Cloudflare that points to the address Railway gives the
service. The Cloudflare proxy is off ("DNS only"), so Railway issues and renews the HTTPS
certificate for the address itself.

On another host, point a DNS record for your address at the server and set up HTTPS there.

### 3. Google sign-in

In the Google Cloud console:

1. Create an OAuth client of type "Web application".
2. Add the authorized redirect URI `https://<your address>/oauth2callback`. For the demo that is
   `https://memory.humem.ai/oauth2callback`.
3. Publish the OAuth consent screen. While it is in testing, only the test users you list can
   sign in.

The app keeps a hash of the account identifier to find each person's memory. It does not write
names or email addresses to its own storage. See the privacy note on the [Demo](demo.md) page.

### 4. The variables

Set these in the host's settings for the service, never in the repository or the image.

| Variable | Value |
|---|---|
| `ARM_AUTH_REDIRECT_URI` | `https://<your address>/oauth2callback` |
| `ARM_AUTH_COOKIE_SECRET` | A long random string, for example from `openssl rand -hex 32` |
| `ARM_AUTH_GOOGLE_CLIENT_ID` | From the OAuth client |
| `ARM_AUTH_GOOGLE_CLIENT_SECRET` | From the same client |
| `OPENROUTER_API_KEY` | Optional. Without it the assistant is off and everything else works |

`ARM_DEMO_DATA` is already `/data` in the image. The limits below have defaults, so they are
optional too.

### 5. The AI assistant and its cost

- Use an OpenRouter key of its own for the server, with a daily spending cap set on the key at
  OpenRouter.
- The app has its own limits: AI replies per account and in total per day, the length of a
  reply, events per memory, and upload size. They are listed with their variables on the
  [Demo](demo.md#host-it) page.

The app's limits keep everyday use small. The cap on the key is the backstop if something goes
wrong.

## Updates

On Railway, merge to `main`. On another host, pull a newer image tag and restart the container.
The memories on `/data` stay.
