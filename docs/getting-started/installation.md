# Installation

Three ways in, by what you want to do.

## Run the demo with Docker

```bash
docker run -p 127.0.0.1:8501:8501 -e ARM_DEMO_LOCAL=1 -v arm-data:/data ghcr.io/humemai/audit-ready-memory
```

Then open <http://localhost:8501>.

- `ARM_DEMO_LOCAL=1` runs the app for one person, without sign-in and without limits. Without
  it, the image refuses to start unless Google sign-in is configured.
- The port is bound to `127.0.0.1` on purpose. With no sign-in, anyone who can reach the port
  can read and delete the memory, so only your own machine should reach it.
- The memory is kept in the Docker volume `arm-data`, so it survives a restart. Remove it with
  `docker volume rm arm-data`.
- Add `-e OPENROUTER_API_KEY` to turn the AI assistant on. Docker then passes the key from your
  shell, and it stays out of the command line. Without a key everything else works.

| Image tag | What it is |
|---|---|
| `latest` | The newest release |
| `0.1.0` and so on | That release |
| `main` | The newest commit on `main`, after its tests pass |

To put it on a server for other people, with Google sign-in, see [Hosting](../guide/hosting.md).

## From source

For the demo, the tests, or to work on the library itself:

```bash
git clone https://github.com/humemai/audit-ready-memory
cd audit-ready-memory
uv sync
```

Start the demo from the clone:

```bash
uv run --extra demo streamlit run demo/app.py
```

## In your own code

Python 3.11 or newer. The database is embedded, so there is nothing to install or run beside
the package itself.

The library is no longer published to PyPI. The project there is archived and holds only
0.0.2, which uses an older database format. Add it from this repository instead:

```bash
uv add git+https://github.com/humemai/audit-ready-memory
```

Add `--tag` and a version, such as `--tag 0.1.0`, to pin a release.

Check it worked:

```bash
uv run python -c "from audit_ready_memory import Memory; print('ok')"
```

The API is usable but not frozen. Use a tag, not a branch, so that your project keeps the
version you tested with.

To try it in a throwaway environment that leaves nothing behind:

```bash
uv run --with "audit-ready-memory @ git+https://github.com/humemai/audit-ready-memory@0.1.0" python
```

## Optional extras

The demo needs Streamlit and the file parsers:

```bash
uv sync --extra demo
```

Everything, including test and documentation tooling:

```bash
uv sync --all-groups --all-extras
```

## Dependencies

Two at runtime:

- `arcadedb` for the local database. This is the native build: it needs no JVM and no server
  component. The wheel is around 66 MB.
- `pydantic` for the event schema.

The `demo` extra adds `streamlit`, `openai`, `pandas`, `openpyxl`, `pypdf`, and
`python-dotenv`.

## Running the tests

```bash
uv run pytest
```

## Configuration

The library itself needs no configuration. The demo reads `OPENROUTER_API_KEY` from the
environment or a `.env` file, and runs without it with the AI chat disabled. Copy
`.env.example` to `.env` to set one. The key is never written to the memory database or the
log.

## Where data goes

`Memory("./memory-db")` creates and uses that directory. It is the whole database: back it
up, move it, or delete it as a unit. Restrict its permissions to the service user, because
content is stored unencrypted.

## Building the docs

```bash
uv sync --group docs
uv run mkdocs serve
```
