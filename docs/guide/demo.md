# Demo

A web app where you write messages, share documents, ask an AI assistant, and then check what the
assistant was shown, what was removed, and why.

## Run it on your machine

With Docker:

```bash
docker run -p 127.0.0.1:8501:8501 -e ARM_DEMO_LOCAL=1 -v arm-data:/data ghcr.io/humemai/audit-ready-memory
```

Then open <http://localhost:8501>. The memory stays in the `arm-data` volume. Add
`-e OPENROUTER_API_KEY` to pass your key from your shell and turn the assistant on.
[Installation](../getting-started/installation.md#run-the-demo-with-docker) explains each part.

Or from a clone:

```bash
git clone https://github.com/humemai/audit-ready-memory
cd audit-ready-memory
uv run --extra demo streamlit run demo/app.py
```

The memory then stays in `demo/data/`. Set `OPENROUTER_API_KEY` (for example in a `.env` file) to
turn the assistant on. Either way, the recalled text is then sent to OpenRouter.

## What to try

1. Load an example. It contains a message whose keep time has already passed.
2. On **Audit log**, pick an AI call to see its method, its token budget, and the ranked items it used, each with a score and a reason.
3. On **Why**, pick an item to see which AI calls used it, and the graph behind that.
4. On **Replay and delete**, remove an item with a reason, then move the replay slider back. Look at the same AI call again: the removed item is still listed, marked as deleted, without its text.
5. On the same tab, record the removal of expired items, and find that deletion on **Audit log**.

## What it looks like

![The chat view with the neighbourhood example. The pump house code is marked as past its keep time and no longer recalled.](../images/demo/chat.jpg)

![The audit log: a table of eight events with their number, kind, time, and summary. The last one is a context for "pump" that used four items.](../images/demo/audit-log.jpg)

![The Why view for one message: it was used by event 7. A graph shows the context linked to the four items it used, and the messages linked in order.](../images/demo/why.jpg)

![The replay view: a slider over the log and the items visible at the chosen point, followed by the keep-time section.](../images/demo/replay.jpg)

## Host it

[Hosting](hosting.md) walks through putting it on a server, with the public demo at
memory.humem.ai as the example. In short: the `Dockerfile` (or the published image) runs the
hosted version unless `ARM_DEMO_LOCAL=1` is set. It needs a disk mounted for the memories and
these variables:

| Variable | Value |
|---|---|
| `ARM_DEMO_DATA` | Folder on the disk, `/data` in the image |
| `ARM_AUTH_REDIRECT_URI` | `https://<your address>/oauth2callback` |
| `ARM_AUTH_COOKIE_SECRET` | A long random string |
| `ARM_AUTH_GOOGLE_CLIENT_ID` | From a Google OAuth client of type "Web application" with that redirect address |
| `ARM_AUTH_GOOGLE_CLIENT_SECRET` | From the same client |
| `OPENROUTER_API_KEY` | Optional. Use a key of its own with a spending limit |

It refuses to start without the sign-in variables, and refuses `ARM_DEMO_LOCAL=1` together with
any of them. Every account gets its own database. Run one instance only, because a memory allows
one writer.

| Limit | Default | Variable |
|---|---|---|
| AI replies per account per day | 30 | `ARM_DEMO_REPLIES_PER_ACCOUNT` |
| AI replies in total per day | 500 | `ARM_DEMO_REPLIES_TOTAL` |
| Length of a reply, in tokens | 600 | `ARM_DEMO_MAX_REPLY_TOKENS` |
| Events per memory | 1,000 | `ARM_DEMO_MAX_EVENTS` |
| Size of an uploaded file, in KB | 200 | `ARM_DEMO_MAX_UPLOAD_KB` |
| Characters kept from a document | 20,000 | `ARM_DEMO_MAX_DOCUMENT_CHARS` |
| Days without a visit before a memory is removed | 90 | `ARM_DEMO_KEEP_DAYS` |

## Privacy note of the hosted demo

**This is a demonstration, not a service. Use made-up information only.**

| Question | Answer |
|---|---|
| Who runs it | HumemAI. Contact: info@humem.ai |
| Signing in | With Google. The server keeps a hashed form of your account identifier to find your memory. The app does not write your name or email address to its own storage. Signing in sets a cookie in your browser |
| What is stored | What you type and upload, and the log of reads and deletions, in a database of your own |
| AI replies | Only when you ask the assistant: your message and the memory it recalls are sent to OpenRouter and the provider of the model |
| How long | Until you delete your account here, or 90 days after your last visit |
| Deleting everything | "Delete my account and data" removes your database from the server |
| Deleting one item | It is hidden from every read but stays in the log. That is how the library works, so that a removal can be shown to have happened |
| Also kept | A count of today's AI replies under the hashed identifier, until the day ends. The hosting provider keeps its own server logs, which can include your IP address |
