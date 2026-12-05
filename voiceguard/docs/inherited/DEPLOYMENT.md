# Publishing and deployment

Nothing has been pushed or deployed. Every step here is yours to run. The recommended public deployment is the
dashboard in demo mode only; it does not expose the API.

## What is verified and what is assumed

| Item | Status |
|---|---|
| Install from lockfiles, demo, tests on Windows 11 / Python 3.12.10 | verified |
| API and dashboard on localhost, both keys, demo mode, file upload | verified (upload injected by script) |
| Linux install and tests | **assumed** until the `ci` workflow passes |
| Docker build and run | **unverified** (no Docker on the development machine); CI builds it |
| Streamlit Community Cloud | **assumed**; never tried. Check its current terms and limits |

## 1. Create the GitHub repository

1. Sign in to your own account at https://github.com and choose **New repository**.
2. Name it `yubi-challenge-voiceguard` (or change the URL below). Choose visibility (the evaluators must be able to read it).
3. Do **not** add a README, `.gitignore` or licence. Create it and copy the HTTPS URL.

## 2. Push

Commits are authored with whatever Git identity this machine already has. Check it first; if it is not
what you want shown, decide before pushing.

```powershell
git log --format="%an <%ae>" -1
```

From the project folder, replacing the URL with yours:

```powershell
git remote add origin https://github.com/ruu1209/yubi-challenge-voiceguard.git
```

```powershell
git push -u origin main
```

A browser window asks you to sign in the first time. If it signs in the wrong account, remove the stored
`git:https://github.com` entry in Windows **Credential Manager** and push again.

Then open the repository's **Actions** tab and wait for `ci` (tests on Windows and Linux, Docker build and
run) to turn green. Do not deploy until it does.

## 3. Deploy the dashboard (Streamlit Community Cloud, one app, no separate API)

Limits can change: https://docs.streamlit.io/knowledge-base/deploy/resource-limits

1. Sign in at https://share.streamlit.io with the GitHub account that owns the repository.
2. **Create app** → from an existing repository. Branch `main`, main file `dashboard/app.py`.
3. **Advanced settings**: Python `3.12`. In **Secrets** enter exactly:
   `VOICEGUARD_DEMO_MODE = "1"`
4. Deploy and wait for dependency installation.

### Verify the public URL
1. The sidebar must say **demo mode**. If it does not, fix the secret before sharing the link.
2. *Audit playground* has no text box or upload, and `demo-otp-request` gives FAIL.
3. *Overview*: run a batch; counts appear.
4. *Benchmarks* shows the committed local results (they were not measured on the host).
5. Open the link in a private window to confirm it works without your login.

Demo mode allows only built-in synthetic samples and batches up to 2,000. Storage is temporary and shared
by all visitors. There is no rate limiting.

## 4. Docker

```powershell
docker build -t voiceguard .
```

Demonstration (exits by itself):

```powershell
docker run --rm voiceguard
```

API on http://localhost:8000/docs. Requests reach the container from a non-loopback address, so an API key is
required. Set both variables to values of your own in your shell first:

```powershell
docker run --rm -p 127.0.0.1:8000:8000 -e VOICEGUARD_API_KEY -e VOICEGUARD_EVENT_API_KEY -e VOICEGUARD_DB=/app/out/api.db voiceguard python -m voiceguard serve --host 0.0.0.0
```

Dashboard on http://localhost:8501:

```powershell
docker run --rm -p 8501:8501 -e VOICEGUARD_DEMO_MODE=1 voiceguard streamlit run dashboard/app.py --server.address 0.0.0.0
```

Add `-v voiceguard-data:/app/out` to keep a database. Health endpoint: `GET /health`.

## 5. Environment variables
See `.env.example`. `.env` files are not read automatically. Never expose the API publicly without
`VOICEGUARD_API_KEY` (choose your own value) and TLS in front. Requests that include non-empty platform events
also require a separate `VOICEGUARD_EVENT_API_KEY`; provide it only to the trusted telephony/IVR/CRM
integration using `X-VoiceGuard-Event-Key`. Dashboard JSON input rejects event claims. Never send real
customer data.

## 6. Troubleshooting

| Symptom | Likely cause and fix |
|---|---|
| `python` not found or wrong version | use `py -3.12`, then the venv's `python.exe` |
| PowerShell blocks `Activate.ps1` | do not activate; call `.\.venv\Scripts\python.exe` directly |
| `ModuleNotFoundError: voiceguard` | run `pip install --no-deps -e .` |
| `no such file ... configs` | package installed outside the checkout: set `VOICEGUARD_HOME` to the project folder |
| `remote origin already exists` | `git remote set-url origin URL` |
| push rejected (non-fast-forward) | the new repository was not empty; recreate it empty |
| Cloud build fails installing packages | confirm Python 3.12 was selected; read the log's first error |
| Cloud app resets or sleeps | expected on free hosting; data is temporary |
| port already in use | `--port 8001`, or `--server.port 8502` for Streamlit |

## 7. Freeze the submission commit

A commit cannot contain its own hash.

1. Compare the project with the organiser's official brief, if you have it.
2. Replace every `TO_BE_FILLED` value in `SUBMISSION.md` and `README.md`. For **Target Commit Hash** in
   `SUBMISSION.md`, write the tested source commit and label it "tested source commit", or write
   "supplied in the submission form".
3. Run `python -m pytest` and `python -m voiceguard demo`.
4. Commit, push, wait for CI to pass.

```powershell
git add -A
```

```powershell
git commit -m "Add candidate details for submission"
```

```powershell
git push
```

```powershell
git rev-parse HEAD
```

Submit exactly that SHA in the form, before **6 December 2026, 2:00 PM IST**. Push nothing to `main`
after the deadline.
