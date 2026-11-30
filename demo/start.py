"""Start the demo, for example in a container.

Hosted, the default: Google sign-in is required, each account gets its own memory, and
limits apply. Required environment variables:

    ARM_DEMO_DATA                 folder on a persistent disk, for the memories
    ARM_AUTH_REDIRECT_URI         https://<your address>/oauth2callback
    ARM_AUTH_COOKIE_SECRET        a long random string
    ARM_AUTH_GOOGLE_CLIENT_ID     from a Google OAuth client of type "Web application"
    ARM_AUTH_GOOGLE_CLIENT_SECRET

It refuses to start unless sign-in is configured, so that a server that is missing its
settings never comes up open to everyone, and writes Streamlit's secrets file from the
variables.

Local, with ``ARM_DEMO_LOCAL=1``: one person on their own machine, no sign-in and no limits.
It needs only ARM_DEMO_DATA, and setting any sign-in variable as well is an error.

Optional in both: OPENROUTER_API_KEY (without it the assistant is off), PORT, and the
limits read in ``demo/hosting.py``. When run as root, it gives up root before starting the
app.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SECRETS = ROOT / ".streamlit" / "secrets.toml"
APP_USER = 10001
SIGN_IN = (
    "ARM_AUTH_REDIRECT_URI",
    "ARM_AUTH_COOKIE_SECRET",
    "ARM_AUTH_GOOGLE_CLIENT_ID",
    "ARM_AUTH_GOOGLE_CLIENT_SECRET",
)
REQUIRED = ("ARM_DEMO_DATA", *SIGN_IN)
GOOGLE_METADATA = "https://accounts.google.com/.well-known/openid-configuration"


def secrets_toml(env) -> str:
    """Streamlit's ``[auth]`` settings. JSON strings are valid TOML strings."""
    quote = json.dumps
    return "\n".join(
        [
            "[auth]",
            f"redirect_uri = {quote(env['ARM_AUTH_REDIRECT_URI'])}",
            f"cookie_secret = {quote(env['ARM_AUTH_COOKIE_SECRET'])}",
            "",
            "[auth.google]",
            f"client_id = {quote(env['ARM_AUTH_GOOGLE_CLIENT_ID'])}",
            f"client_secret = {quote(env['ARM_AUTH_GOOGLE_CLIENT_SECRET'])}",
            f"server_metadata_url = {quote(GOOGLE_METADATA)}",
            "",
        ]
    )


def missing(env) -> list[str]:
    return [name for name in REQUIRED if not env.get(name)]


def choose_mode(env) -> str:
    """``"hosted"`` or ``"local"``, or :class:`ValueError` saying what to change."""
    local = env.get("ARM_DEMO_LOCAL", "")
    if local not in ("", "0", "1"):
        raise ValueError(f"ARM_DEMO_LOCAL is {local!r}: set it to 1 for local mode, or leave it out")
    if local == "1":
        given = [name for name in SIGN_IN if env.get(name)]
        if given:
            raise ValueError(
                "ARM_DEMO_LOCAL=1 runs without sign-in, but "
                f"{', '.join(given)} {'is' if len(given) == 1 else 'are'} set: "
                "remove ARM_DEMO_LOCAL to host it with sign-in, or remove the sign-in variables"
            )
        if env.get("ARM_DEMO_HOSTED") == "1":
            raise ValueError("ARM_DEMO_LOCAL=1 and ARM_DEMO_HOSTED=1 contradict each other")
        if not env.get("ARM_DEMO_DATA"):
            raise ValueError("set ARM_DEMO_DATA to the folder that keeps the memory")
        return "local"
    absent = missing(env)
    if not absent:
        return "hosted"
    message = f"set {', '.join(absent)}"
    if all(name in absent for name in SIGN_IN):
        message += ", or ARM_DEMO_LOCAL=1 to run it for one person without sign-in"
    raise ValueError(message)


def drop_root(data_dir: Path, *also: Path) -> None:
    for path in [data_dir, *data_dir.rglob("*"), *also]:
        os.chown(path, APP_USER, APP_USER)
    os.setgroups([])
    os.setgid(APP_USER)
    os.setuid(APP_USER)
    os.environ["HOME"] = "/home/app"


def main() -> None:
    try:
        mode = choose_mode(os.environ)
    except ValueError as reason:
        sys.exit(f"not starting: {reason}")
    data_dir = Path(os.environ["ARM_DEMO_DATA"])
    data_dir.mkdir(parents=True, exist_ok=True)
    owned = []
    if mode == "hosted":
        os.environ["ARM_DEMO_HOSTED"] = "1"
        SECRETS.parent.mkdir(parents=True, exist_ok=True)
        SECRETS.touch(mode=0o600)
        SECRETS.chmod(0o600)
        SECRETS.write_text(secrets_toml(os.environ))
        owned.append(SECRETS)
    if os.getuid() == 0:
        drop_root(data_dir, *owned)
    os.chdir(ROOT)
    os.execv(
        sys.executable,
        [
            sys.executable,
            "-m",
            "streamlit",
            "run",
            "demo/app.py",
            "--server.headless=true",
            "--server.address=0.0.0.0",
            f"--server.port={os.environ.get('PORT', '8501')}",
        ],
    )


if __name__ == "__main__":
    main()
