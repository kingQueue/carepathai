# CI and releases

[Back to the README](../README.md)

## Website and CI

The project website is in its own repository,
[carepath_website](https://github.com/kingQueue/carepath_website), and is published at
https://kingqueue.github.io/carepath_website/.

`.github/workflows/ci.yml` runs ruff, `manage.py check`, pytest, and `terraform validate` for the
cheap stack on every pull request and every push to `main` or `release`. CI needs no Google Cloud
credentials.

## Releasing

Work lands on `main`. The `release` branch holds what ships, and merging into it releases and
deploys:

1. Open a pull request from `main` to `release` and merge it. Put `[minor]` or `[major]` in its
   title for a bigger version step; otherwise the last number goes up (`v1.0.1` to `v1.0.2`).
   Leave the description empty and GitHub writes it from the commits within a minute, and keeps it
   up to date. It never changes a description you wrote yourself.
2. The **release** workflow waits for **CI** and **Red Red Oak** to pass on that commit, then
   publishes the tag and GitHub release. If either fails, nothing is released.
   Red Red Oak looks only at what changed since the last commit that passed: changed files, new or
   updated libraries, and the image when the Dockerfile or a dependency file changed. To scan
   everything, run the **Red Red Oak** workflow by hand from the Actions tab.
3. It deploys that tag with `deploy-release.ps1`: image builds, security gate, the release gate on
   Gemini, then the app. The app keeps its old version unless the gates pass. Each deploy costs a
   little for the builds and Gemini calls. It does not scan the images; see **Image
   vulnerabilities** in [Google Cloud](google-cloud.md).

The MCP server ships from the pushed `main` of `healthcare_ops_mcp` at that moment.

**To go back,** run the workflow from the Actions tab on the `release` branch with an earlier tag.
The same field retries a version whose deploy failed.

**Connect GitHub to Google Cloud (once).** Until this is done, versions are published but not
deployed. Run this on a PC signed in to gcloud as the project owner, then add the variable it
prints to the repository:

```powershell
.\deploy\scripts\setup-github-deploy.ps1 -ProjectId carepathai-516523
```

- No key is stored. Google accepts only a short-lived identity from `release.yml` on the
  `release` branch, in the `production` environment. Anyone who can merge to `release` can
  deploy, so protect that branch.
- The deploy account cannot edit project access, create service accounts or change who may sign in
  (`iap_principals`). Deploy a change to any of those from your PC.
- `terraform.tfvars` stays out of Git; the script copies it to the private Terraform state bucket.
  Run it again with `-SettingsOnly` after changing the file.
- Actions logs are public, so the full deploy log is saved in the same private bucket.

**From a PC,** the same tag can still be deployed (`-CheckOnly` stops before Google Cloud):

```powershell
.\deploy\scripts\deploy-release.ps1 -Tag v1.0.1 -ProjectId carepathai-516523 -SkipBudget
```

**Accepted vulnerabilities.** The security gate blocks known vulnerabilities in Python packages,
and the image scan run by hand reports those in the whole image, except the few listed, with an
expiry date, under `_ACCEPTED_VULNERABILITIES` in `cloudbuild.security.yaml` and
`cloudbuild.scan.yaml`.
