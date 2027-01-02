# AGENTS.md

aiomvm: async client of the JSON API of MVM's Android app, used by [ha-mvm](https://github.com/FabianGabor/ha-mvm). Findings about the API are in `.github/project-memory.md` of that repository.

- `auth.py` holds the login (authorization code with PKCE) and token refresh, `client.py` the requests, `parsers.py` and `values.py` the pure parsers, `models.py` the results, `errors.py` the exceptions. `__init__.py` lists the public names; changing one is a breaking change.
- No Home Assistant imports. Never create an `aiohttp.ClientSession`.
- Never log or put into errors, fixtures or commits: tokens, passwords or data of a real account. Requests follow no redirects.
- MVM has reCAPTCHA on the login: never automate or bypass it, and don't use the password grant.
- Dictation records data at MVM: never retry `befejezes`, never call it from tests against MVM.
- A missing or implausible value is `None`, never a guess.
- Checks before committing: the commands under „Development” in `README.md`. Tests never use the network; coverage stays at 95 % or more.
- Code, comments and documentation are English; commit messages and PR titles are Hungarian after an English Conventional Commits prefix.
- Every feature and fix has its own branch from `dev` and goes through a PR into `dev` (squash). `beta` takes PRs only from `dev`, `main` only from `beta`, as merge commits. Merging into `beta` publishes a beta on PyPI, into `main` a stable release; the latter only with the maintainer's explicit approval. A version on PyPI can't be replaced.
- Versions are `year.month.patch`.
- PyPI trusts `release.yml` and the environment `pypi` (Trusted Publisher); renaming either needs a change on PyPI.
- Pin GitHub Actions to a full commit SHA with a version comment.

## Working rules

- Every new feature and bug gets a new GitHub issue, and its pull request is linked to it: `Closes #N` in the pull request body and in the squash commit body (GitHub closes the issue when that commit reaches `main`). Write issue and pull request descriptions in Hungarian where possible.
- Every feature and bug fix is tested thoroughly, edge cases included; the goal is coverage close to 100 %.
- Every review finding that holds gets a regression test, or a ruff or other linter rule that catches it; if neither makes sense, say why in the reply to the finding.
- Branch names describe the work: `feat/…`, `fix/…` or `chore/…` with a short Hungarian name without accents, e.g. `fix/diktalas-biztonsag`. Don't use generated session names.
- Use GitHub stacked pull requests when pull requests of this repository depend on each other.
- Don't merge into `beta` while a stable release is running.
