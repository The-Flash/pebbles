# Contributing

Use [Conventional Commits](https://www.conventionalcommits.org/en/v1.0.0/) for commit messages and pull request titles:

```text
feat(notes): add note search
fix(auth): reject expired credentials
feat(api)!: change the note response format
```

Optional scopes describe the part of the application that changed. A breaking change can also be declared with a `BREAKING CHANGE:` footer in the commit body.

| Commit | Version bump | Example starting at 0.1.0 |
| --- | --- | --- |
| `feat: ...` | Minor | 0.2.0 |
| `fix: ...` | Patch | 0.1.1 |
| `feat!: ...`, `fix!: ...`, or another type with `!` | Major | 1.0.0 |
| Any commit with a `BREAKING CHANGE:` footer | Major | 1.0.0 |
| `docs: ...`, `chore: ...`, `ci: ...`, or `test: ...` without breaking changes | None | 0.1.0 |

Use **Squash and merge**, keeping the Conventional Commit PR title as the final commit subject. This preserves the release intent even if intermediate commits are not conventional. If using a regular merge or rebase, ensure the individual commit messages are conventional. The highest bump among unreleased commits wins; breaking changes cause a major bump even before version 1.0. The PR-title workflow validates the title but does not change repository merge settings or branch protection.

## Releases

On a push to `main` after a merge, the Publish image workflow:

1. Runs the tests.
2. Uses the existing [GitHub Tag Action](https://github.com/mathieudutour/github-tag-action) to calculate the next SemVer version from commits since the latest `v*` release tag, using the Conventional Commits parser. No matching commits means no release; `perf` commits also use the action's standard patch rule.
3. Runs `uv version` to update `pyproject.toml` and `uv.lock` together, then commits them with `chore(release): ... [skip ci]` and creates a matching `vX.Y.Z` tag. Both refs are pushed atomically.
4. Builds that release commit and publishes `ghcr.io/the-flash/pebbles:X.Y.Z` and `ghcr.io/the-flash/pebbles:X.Y.Z-<release-commit-sha>`.
5. Updates `overlays/black/kustomization.yaml` in `The-Flash/pebble_infra` to the commit-specific image, validates the rendered overlay, and pushes the change to `main`. Argo CD auto-sync then deploys it.

`pyproject.toml` is the version source for Swagger/OpenAPI too. Do not manually bump the version for ordinary changes. Before the first release tag, the current project version is the baseline and the action examines the existing history. There are no historical Conventional Commits in this repository before this automation.

Release commits use `GITHUB_TOKEN`, which does not start another push workflow, and also include `[skip ci]`. Image publishing happens in the same workflow, so it does not depend on a second workflow being triggered by a bot commit or tag. Pull requests run tests without releasing or publishing images. Manual runs on `main` can retry publishing the current version after a failed build.

The release job requires `contents: write`. If repository rules require pull requests for all changes or restrict tag creation, an administrator must explicitly allow the automation to push release commits and tags. The workflow never force-pushes. If another commit lands on `main` during a release, the push fails safely; a later run can process the pending changes. GHCR publishing continues to use the existing `CR_PAT` Actions secret.

## Automatic black deployments

Add an Actions secret named `INFRA_REPO_TOKEN` to **The-Flash/pebbles**. It must grant **Contents: Read and write** on **The-Flash/pebble_infra**, for example through a fine-grained personal access token restricted to that repository. The default workflow token cannot write to another repository. This credential is separate from `CR_PAT` (GHCR publishing), the cluster's image pull Secret, and the application API key.

After a successful image build, the workflow checks out the infrastructure repository and uses `kustomize edit set image` to create or update only the black overlay's image override. It leaves the base Deployment image unchanged. The resulting overlay must render the exact published image before the workflow commits it. Publishing failures skip the infrastructure update, and rerunning the same image update produces no commit when the overlay is already current.

The token must be allowed to push to the infrastructure repository's `main` branch under its branch rules. Concurrent infrastructure edits cause a normal push rejection rather than being overwritten; rerun the update after resolving any conflict. No Kubernetes or Argo CD credentials are required in GitHub Actions: Argo CD watches the infrastructure commit and performs the deployment. A successful Git push confirms desired state was updated; application rollout health is checked in Argo CD.
