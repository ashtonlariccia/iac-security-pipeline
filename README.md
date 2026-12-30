# ward

ward decides whether a push to my website is safe to go live. It checks the files, opens a preview in a real browser, and publishes only if everything passes. After publishing, it checks the live site and puts the last good version back if something is wrong.

## What happens on a push

1. You push to `main`. Cloudflare Pages publishes that commit to a preview address.
2. ward checks the files.
3. ward opens the preview and checks what the server really sends.
4. If every check passes, ward moves the `live` branch to that commit, and Cloudflare publishes it.
5. ward checks the live site. If it fails, ward puts the version before back on `live`.

| Check | Blocks when |
| --- | --- |
| Leaked secrets | A key, token or password is in the files or the git history |
| Workflow safety | A GitHub Actions workflow can be hijacked or has more access than it needs |
| Security headers | A header is missing or weaker than [the rules](ward/rules.toml) |
| Scripts and outside content | A page loads something from another site, or has script or style written inside it |
| Page health | A page errors, or one of the site's own links or files is broken |

A link to another site that doesn't answer is only a warning. A check that can't finish counts as a failure.

The rules are in this repo, so a push to the website can't loosen them. ward also ignores "allow" comments and scanner settings in the website's repo.

## Add it to a website

The website must be a folder of plain files, published by a Cloudflare Pages project that is connected to its GitHub repo and has no build command.

1. Create a `live` branch from `main`.
2. In the Cloudflare project, go to **Settings > Build > Branch control**. Set the production branch to `live` and leave preview branches on.
3. Add `.github/workflows/ward.yaml`, using the full commit hash of the ward version you want:

```yaml
name: ward
on:
  push:
    branches: [main]
permissions: {}
jobs:
  ward:
    permissions:
      contents: write # move the live branch
      checks: read # find the preview address
    uses: ashtonlariccia/ward/.github/workflows/ward.yaml@<commit hash>
    with:
      project: <Cloudflare Pages project>
```

ward needs no secrets, because Cloudflare does the publishing.

To stop anything else from moving `live`, add a branch ruleset for it in GitHub that requires the `ward / check` status check. This is untested, and it may stop ward from putting an old version back when a push also changed workflow files.

## Limits

- A secret pushed to a public repo is already exposed. ward keeps it off the website, but you still have to replace it.
- Previews are public to anyone who has the address, including previews of blocked pushes.

## Work on ward

`python -m unittest` builds broken copies of a small site and fails if ward lets one through. It needs [Betterleaks](https://github.com/betterleaks/betterleaks) on your path, the packages in `requirements.txt`, and Chrome. Set `WARD_BROWSER` to use another Chromium.
