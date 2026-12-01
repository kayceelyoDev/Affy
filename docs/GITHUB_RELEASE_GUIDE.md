# GitHub Open-Source Release & Protection Guide (`kayceelyoDev/Affy`)

This guide walks you through publishing **Affy** as a public open-source project on GitHub so that:
- Anyone can clone, download, fork, and install it with one terminal command.
- **Nobody** can push commits or create branches on your repository (`kayceelyoDev/Affy`).
- External contributors can open Pull Requests from their own forks, and **only you (`@kayceelyoDev`)** can review, approve, and merge changes.
- Your personal server data (`data/`, `.env`, `.env.seed`, `legacy_private/`) is never exposed.

---

## 1. Pre-Publish Safety Verification

Run these checks locally before switching the repository visibility to Public:

1. **Verify sensitive files are NOT tracked by git:**
   ```bash
   git status --ignored
   git ls-files | grep -E "(\.env$|\.env\.seed|^data/|legacy_private|\.vault\.key|\.session\.key|\.db$)"
   ```
   The second command should output **nothing**.

2. **Run the secret & privacy scanner:**
   ```bash
   python scripts/scan_secrets.py
   ```
   Confirm it prints: `Secret scan PASSED: 0 secrets found across all tracked files.`

3. **Optional — Start with a clean public commit history (Recommended if you ever tested private values in older commits):**
   Even though automated checks passed, if you want a completely fresh single initial commit before going public (preserving all current files without past commit history):
   ```bash
   # Make sure all your changes are committed or staged first, then:
   git checkout --orphan public-main
   git add -A
   git commit -m "feat: initial open-source release of Affiliate Autopilot (Affy)"
   git branch -M main
   # Force-push ONLY before the repo is public and anyone else has cloned it:
   git push -u origin main --force
   ```
   *(If your current commit history is already clean, simply commit and `git push origin main` normally.)*

---

## 2. Make the Repository Public

1. Open `https://github.com/kayceelyoDev/Affy` in your browser.
2. Go to **Settings → General → Danger Zone**.
3. Click **Change repository visibility → Make public**.

> **How GitHub permissions work by default:** Making a repository Public lets anyone **view, clone, download, and fork** the code. They **cannot** push commits, create branches, edit files, or merge Pull Requests on `kayceelyoDev/Affy` unless you explicitly add them under **Settings → Collaborators**.

---

## 3. Lock Down `main` & Require Your Approval (Rulesets)

Even though outsiders can't push, configuring a **Repository Ruleset** guarantees that **every** change goes through a reviewed Pull Request and passing CI checks, and stops anyone from creating branches or force-pushing:

1. Go to **Settings → Rules → Rulesets → New ruleset → New branch ruleset**.
2. **Ruleset Name:** `Protect main branch`
3. **Enforcement status:** `Active`
4. **Target branches:** Click **Add target → Include default branch** (this protects `main` / `master`).
5. Under **Branch protections**, enable:
   - **Restrict deletions** (blocks deleting `main`)
   - **Block force pushes**
   - **Require a pull request before merging**:
     - Required approvals: **`1`**
     - Enable **Dismiss stale pull request approvals when new commits are pushed**
     - Enable **Require review from Code Owners** (reads `.github/CODEOWNERS`, which is locked to `* @kayceelyoDev`)
   - **Require status checks to pass**:
     - Add `Lint, Secret Scan & Test`
     - Add `Build Cross-Platform Affy Wheel`
6. Click **Create**.

### Optional: Block New Branches on Your Repo (Allow Fork PRs Only)
Because outside users have read-only access, they automatically cannot create branches on `kayceelyoDev/Affy` — they have to fork to their own GitHub account first and submit a PR from their fork.
- Never add untrusted users under **Settings → Collaborators**.
- Under **Settings → Actions → General → Fork pull request workflows from outside collaborators**, select **Require approval for first-time contributors** (this prevents strangers from running CI workflows on your repo without your click!).

---

## 4. Enable GitHub Security Protections

1. Go to **Settings → Code security** (or **Security & analysis**).
2. Enable:
   - **Dependabot alerts** & **Dependabot security updates**
   - **Secret scanning**
   - **Push protection** (blocks accidental secret pushes automatically)

---

## 5. Publish Your First Release (`v1.0.0`)

Once your code is pushed to `main`, create and push a version tag so GitHub Actions automatically builds:
- The cross-platform Python wheel (`affy_autopilot-1.0.0-py3-none-any.whl`) with the React UI prebuilt inside, attached to a GitHub Release (used by `install.sh` and `install.ps1`).
- Multi-arch Docker images (`linux/amd64` and `linux/arm64`) pushed to `ghcr.io/kayceelyodev/affy:latest`.

Run:
```bash
git tag v1.0.0
git push origin v1.0.0
```

Wait for the **CI/CD Pipeline** workflow under the **Actions** tab to finish green.

---

## 6. Make Your Docker Packages Public (Crucial Step!)

GitHub Container Registry (`ghcr.io`) creates new container packages as **Private by default**, even when your repository is Public. If you skip this step, `docker run ghcr.io/kayceelyodev/affy:latest` will fail with `denied` for other users!

1. Go to your GitHub profile (`https://github.com/kayceelyoDev?tab=packages`).
2. Click the **`affy`** package (and `autopilot-api`, `autopilot-frontend`, `autopilot-worker`, `autopilot-bot` if published).
3. Click **Package settings** (bottom right).
4. Scroll to **Danger Zone → Change visibility → Public**.

---

## 7. Test the End-User Experience

Test on a clean machine (or new folder/container) to verify everything works end-to-end:

- **Windows (PowerShell):**
  ```powershell
  irm https://raw.githubusercontent.com/kayceelyoDev/Affy/main/install.ps1 | iex
  ```
- **macOS / Linux:**
  ```bash
  curl -fsSL https://raw.githubusercontent.com/kayceelyoDev/Affy/main/install.sh | sh
  ```
- **Docker:**
  ```bash
  docker run -d --name affy -p 127.0.0.1:18091:8091 -v affy_data:/app/data ghcr.io/kayceelyodev/affy:latest
  ```

---

## 8. (Optional) Publish to PyPI so `uvx affy-autopilot` Works Globally

If you want developers to run it directly from PyPI without even an install script:
1. Create an account at `https://pypi.org`.
2. Go to **Your Account → Publishing → Add a new pending publisher** (Trusted Publishing):
   - **PyPI Project Name:** `affy-autopilot`
   - **Owner:** `kayceelyoDev`
   - **Repository:** `Affy`
   - **Workflow name:** `ci.yml`
   - **Environment name:** `pypi`
3. Add a `pypi-publish` job using `pypa/gh-action-pypi-publish@release/v1` triggered on `v*` tags.
