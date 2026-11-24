# Publish Tulshe to GitHub and check every push

Use `arupcsedu/tulshe` as a private repository. The project already has a local
Git history on `main`; keep that history. Commit the workflow before the first
push so that the first publication also triggers CI.

The November 23 publication preflight found no configured remote and no GitHub
CLI login on this server. Publication has therefore not been performed. The
read-only [preflight receipt](../../artifacts/verification/github-publication/preflight-20261123.json)
records the audited commit, complete-history size and credential-pattern scan.

## Authenticate on the server

Run these commands in your SSH terminal, completing the device/browser flow as
`arupcsedu`. The `workflow` scope permits pushing the workflow file. GitHub CLI
documents the [browser authentication flow](https://cli.github.com/manual/gh_auth_login).

```sh
cd /raid/arup/tulshe
gh auth login --hostname github.com --git-protocol https --web --scopes repo,workflow
gh auth setup-git --hostname github.com
gh auth status
gh api user --jq .login
```

The last command should print `arupcsedu`. Authentication belongs in GitHub CLI's
credential storage, outside this repository.

## Create the private repository and push

Check the final local commit and remote state, then publish:

```sh
git status --short
git log -1 --oneline
git remote -v
gh repo create arupcsedu/tulshe --private --source=. --remote=origin --push
```

`--source`, `--private`, `--remote` and `--push` are the documented
[GitHub CLI existing-repository options](https://cli.github.com/manual/gh_repo_create).
This uses the existing `main` history and creates `origin`.

If `arupcsedu/tulshe` already exists, inspect it instead of creating another
repository:

```sh
gh repo view arupcsedu/tulshe --json nameWithOwner,isPrivate,defaultBranchRef,url
git remote add origin https://github.com/arupcsedu/tulshe.git
git push -u origin main
```

Use that alternative only when `origin` is absent and the remote is empty or
already shares this history. For a remote with other commits, first fetch and
review its history; do not force-push over it.

The local `.data`, `.env`, `.venv`, `.tools`, model checkpoints and runtime
credentials stay outside Git. The audited history's largest blob is an original
engineering sample video of about 1.8 MB; no blob approaches GitHub's 100 MB enforced
object limit. See [GitHub's repository limits](https://docs.github.com/en/repositories/creating-and-managing-repositories/repository-limits).
The repository includes model provenance and a supplied design PDF;
no top-level open-source application license has been assigned. Private visibility
preserves the current intended access scope.

## Confirm the push and Actions run

```sh
git remote -v
git ls-remote --exit-code origin refs/heads/main
gh repo view arupcsedu/tulshe --json nameWithOwner,isPrivate,url
gh workflow list --repo arupcsedu/tulshe
gh workflow view push-ci.yml --repo arupcsedu/tulshe
gh run list --repo arupcsedu/tulshe --event push --commit "$(git rev-parse HEAD)" --limit 5
gh run watch --repo arupcsedu/tulshe --exit-status
```

Select the push run for the current commit when `gh run watch` prompts. The
repository's **Actions** tab also shows the run and its logs. The initial push
must complete on GitHub before a remote run can be observed.

GitHub Actions is enabled by default. If account policy restricts it, open
**Settings → Actions → General** and allow the actions used by the committed
workflow, retaining its read-only repository permissions. See
[GitHub's Actions settings](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/enabling-features-for-your-repository/managing-github-actions-settings-for-a-repository).

Each push checks that push's head commit. Keep Actions enabled and avoid commit
messages containing skip directives: GitHub suppresses `push` workflows for
those directives, as documented in
[Skipping workflow runs](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/skip-workflow-runs).

## Later changes

```sh
git add path/to/changed-file
git commit -m "Describe the change"
git push
```

The committed `.github/workflows/push-ci.yml` workflow is **Push CI**, with the
**Backend and web (CPU)** check. It runs for all pushed branches and tags, every
pull request, and manual dispatch, without cancelling earlier runs. It checks
the portable backend/web paths on hosted CPU
runners. Actual two-A100 inference, licensed-model access, external supplier
accounts, human quality and device acceptance retain their separately stated
prerequisites; a CPU CI pass does not perform those campaigns.
