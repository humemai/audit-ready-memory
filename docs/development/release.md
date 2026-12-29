# Release Workflow

A release is a Docker image of the demo app, a GitHub release, and a versioned docs build.
Nothing new is published to PyPI: the project there is archived and holds only 0.0.2. People
who use the library in their own code add it from this repository, pinned to a release tag
(see [installation](../getting-started/installation.md#in-your-own-code)).

## Build checks

Pull requests run the tests, the benchmark set, the examples, and a check of the image: it
refuses to start without sign-in settings, and starts with `ARM_DEMO_LOCAL=1`. Non-tag pushes and
pull requests build the docs site to catch navigation and Markdown errors.

## Every push to main

`release.yml` runs the same tests, then builds the image and pushes it as
`ghcr.io/humemai/audit-ready-memory:main`. Its package version is a development version that
setuptools-scm derives from the last tag.

## Release steps

1. Add a section for the version to `CHANGELOG.md`, headed `## <version>, <date>`, and merge it.
   For a stable release, update the [installation guide](../getting-started/installation.md)
   and its example check in `tests/test_examples.py` to match the release and its database layout.
   The release notes are taken from that section, and the release fails if it is missing.
2. Tag the merge commit on `main` with the bare version and push the tag:

    ```bash
    git tag 0.1.0
    git push origin 0.1.0
    ```

3. The tag starts two workflows.
    - `release.yml` checks the tag, runs the tests, builds the image with the tag as its package
      version, checks that version inside the image, pushes `:<version>` and `:latest`, and
      creates the GitHub release with the changelog section as its notes.
    - `deploy-docs.yml` deploys the docs for that version and points `latest` at it.
4. Check the result:
    - `docker run --rm --entrypoint /app/.venv/bin/python ghcr.io/humemai/audit-ready-memory:<version> -c "import audit_ready_memory; print(audit_ready_memory.__version__)"`
      prints the version.
    - The release page at `https://github.com/humemai/audit-ready-memory/releases/tag/<version>`
      shows the changelog section.
    - The docs at `https://docs.humem.ai/audit-ready-memory/latest/` show the version.

The public demo at memory.humem.ai does not wait for a tag: Railway deploys every commit on
`main` (see [Hosting](../guide/hosting.md)).

## Tags

Release tags are bare versions with no `v`: `0.1.0`, `0.1.0.dev0` for a pre-release, and
`0.1.0.post1` for a post-release. Any other tag fails the release workflow. A pre-release gets
`:<version>` only, not `:latest`, and its GitHub release is marked as a pre-release. Releases up
to 0.0.2 were tagged `v0.0.x`.

## Docs deployment

- Pushing a release tag deploys a versioned docs build and points the `latest` alias at it.
  Nothing on the published site changes until a tag is pushed.
- Manual workflow dispatch can also deploy a selected version, with `latest` as a choice.
- The deployed site is published under `https://docs.humem.ai/audit-ready-memory/`, and the
  current version is at [`/latest/`](https://docs.humem.ai/audit-ready-memory/latest/). Link
  to the `latest` path from outside the docs; the bare prefix redirects, but paths below it
  such as `/audit-ready-memory/guide/memory-model/` do not resolve.

## Version aliases

Tagged releases can be published as `latest` through the deploy workflow, matching the pattern
used in other HumemAI docs repositories.
