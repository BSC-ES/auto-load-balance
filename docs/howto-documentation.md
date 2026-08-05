# Documentation how-to

This guide explains how to write, validate, publish, and maintain AutoLB documentation.

## Tooling

AutoLB uses **MkDocs** with the **Material for MkDocs** theme. Read the Docs hosts and builds the site; it does not write the documentation.

The repository contains:

```text
.readthedocs.yaml       Read the Docs build configuration
mkdocs.yml              Site name, theme, and navigation
docs/                   Markdown source files
docs/requirements.txt   Documentation build dependencies
```

MkDocs is preferred because the project documentation is Markdown-based and does not currently need extensive Python API generation. Consider Sphinx only if a substantial API reference is required later.

## Documentation structure

Keep the public documentation short and use the [Diátaxis](https://diataxis.fr/) structure:

| File | Purpose |
| --- | --- |
| `index.md` | Overview and navigation |
| `quickstart.md` | One short, tested example per implemented case |
| `configuration.md` | Configuration reference |
| `operations.md` | Monitoring, restart, failures, and results |
| `architecture.md` | Short explanation of the optimizer and adapters |
| `development.md` | Tests and contribution workflow |
| `howto-documentation.md` | This maintenance guide |

Use one source of truth. Do not duplicate long sections between `README.md` and `docs/`. Keep `.agents/` plans and reports out of the public navigation.

## Writing rules

- Prefer short pages and direct instructions.
- Use one clear task or question per page.
- Keep examples copy/pasteable and test them before publishing.
- Use placeholders such as `<EXPID>` for temporary values.
- Do not include credentials, personal paths, private tokens, or transient experiment IDs.
- Document stable interfaces, not implementation details that change frequently.
- Update documentation in the same merge request as the code change.
- Remove obsolete instructions rather than adding warnings around them.

## Local workflow

Create a documentation environment outside the project runtime environment:

```bash
python -m venv .venv-docs
source .venv-docs/bin/activate
python -m pip install -r docs/requirements.txt
```

Preview while editing:

```bash
mkdocs serve
```

Build strictly before opening a merge request:

```bash
mkdocs build --strict
```

The documentation build must be self-contained. It must not require MN5 modules, SSH access, ScriptEngine, Lucia, or compiled EC-Earth binaries.

## Read the Docs setup

There is a one-time administrative setup:

1. Connect the Read the Docs account to GitLab.
2. Import this repository as a Read the Docs project.
3. Keep `.readthedocs.yaml` at the repository root.
4. Confirm the default branch and documentation configuration.
5. Verify that the GitLab webhook is active.
6. Enable pull-request previews and build status checks when available.

After setup, Read the Docs automatically:

- builds pushes received through the webhook;
- reports build success or failure;
- can build pull-request previews;
- can synchronize branches and tags as documentation versions.

Content quality, dependency updates, and example correctness are not automatic; they remain review responsibilities.

The relevant official guides are:

- [Adding a project](https://docs.readthedocs.com/platform/stable/intro/import-guide.html)
- [Git integration](https://docs.readthedocs.com/platform/stable/reference/git-integration.html)
- [MkDocs on Read the Docs](https://docs.readthedocs.com/platform/stable/intro/mkdocs.html)
- [Configuration file](https://docs.readthedocs.com/platform/stable/config-file/v2.html)
- [Reproducible builds](https://docs.readthedocs.com/platform/stable/guides/reproducible-builds.html)

## Reproducible builds

Keep the build environment versioned in Git:

- define the operating-system and Python versions in `.readthedocs.yaml`;
- pin tested documentation dependencies in `docs/requirements.txt`;
- update dependencies deliberately and rebuild locally;
- use the same strict build locally and in CI where possible.

After the first successful build, replace unpinned dependencies in `docs/requirements.txt` with the tested versions and update them periodically.

## Git workflow

1. Create a branch for documentation changes.
2. Edit Markdown and navigation.
3. Run `mkdocs build --strict`.
4. Review the local site, especially links and code blocks.
5. Open a merge request.
6. Review the Read the Docs preview and build status.
7. Merge to `main` only when the preview is correct.

Use `main` for the latest documentation. Publish stable documentation from release tags when a release process exists.

## Access caveat

The AutoLB repository is hosted on BSC GitLab. Read the Docs must be able to clone the repository:

- public repositories may work with Read the Docs Community;
- private or internal repositories may require Read the Docs Business;
- if the BSC GitLab instance cannot be accessed by Read the Docs, use an approved internal GitLab Pages setup or another accessible mirror.

Check repository access before relying on automatic builds.
