# Contributing to Affiliate Autopilot (Affy)

Thank you for your interest in contributing to Affiliate Autopilot!

## How Contributions Work

Affy follows the standard open-source **Fork & Pull Request** model:
- Anyone can clone, download, and fork this repository for local use.
- Direct pushes and branch creation on the main repository are restricted to the maintainer (`@kayceelyoDev`).
- To propose a change, fork the repository, create a feature branch on your fork, and open a Pull Request against `main`.
- All Pull Requests require passing CI checks (`lint-and-test`, secret scan, wheel build) and explicit approval from `@kayceelyoDev` before merging.

## Development Guidelines

1. **Python Standards:**
   - Python 3.12+
   - Format and lint with `ruff`
   - Async-first for FastAPI endpoints and DB queries

2. **Frontend Standards:**
   - React 18, TypeScript, Tailwind CSS
   - High information density, monochromatic B&W theme
   - Accessibility (WCAG AA) and mobile responsiveness

3. **Security:**
   - Never commit API keys, tokens, passwords, chat IDs, database files, or private media.
   - Run `python scripts/scan_secrets.py` and `gitleaks` before committing.
   - All external API tokens must reside exclusively in the encrypted secrets vault.

4. **Testing:**
   - Add unit/security tests alongside changes under `backend/tests/` and `frontend/src/__tests__/`.
   - Run `pytest backend/tests -v` before opening a Pull Request.
