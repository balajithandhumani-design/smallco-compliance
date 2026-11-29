# Client onboarding form

A friendly, mobile-friendly web form that small companies fill in themselves. It collects everything
the compliance calendar needs and turns it into `profile.toml` (what the calendar reads) and
`records.toml` (CIN, PAN, directors, auditor, contacts).

- Asks only what applies: OPC, Private Limited, Public unlisted, Section 8 or LLP.
- Checks CIN (and that its type code matches the entity), LLPIN, GSTIN (including the check
  character and the PAN inside it), DIN/DPIN, PAN, FRN, email and Indian mobile numbers.
- Shows the client their filings for the next 12 months before they send, using the same rules as
  the Python engine (`tests/test_onboarding_web.py` checks they agree).
- Saves a draft on the client's own device until they send it.

It is a static page (no server of ours), so it can be hosted free on GitHub Pages. Submissions go to
**your own** Google Sheet and Drive through a small Google Apps Script, so client data never sits in
this public repository or on a third-party form service.

```
client's phone ──POST──▶ your Apps Script web app ──▶ private Google Sheet row
                                                   ├─▶ Drive folder: submission.json, profile.toml, records.toml
                                                   └─▶ email to you
```

## One-time setup (about 10 minutes)

### 1. Put the form online

1. In the repository, go to **Settings > Pages**, and under **Build and deployment** set **Source**
   to **GitHub Actions**.
2. Merge to `main` (or run the **pages** workflow from the Actions tab). The form is then live at
   `https://<your-github-username>.github.io/smallco-compliance/onboarding/`.

Until step 2 below is done the page shows a "preview mode" banner, and clients can only download
their answers.

### 2. Receive submissions privately

1. Create a new Google Sheet (for example "Client onboarding"). Keep it private.
2. In the sheet, open **Extensions > Apps Script**. Delete the sample code and paste in
   [`apps-script/Code.gs`](apps-script/Code.gs). Save.
3. Choose the `setup` function in the toolbar and click **Run**. Google asks you to allow access to
   Sheets, Drive and Gmail for your own account; allow it.
4. Click **Deploy > New deployment**, type **Web app**, "Execute as": **Me**, "Who has access":
   **Anyone**. Click **Deploy** and copy the **Web app URL** (ends in `/exec`).
5. Paste that URL into `submitUrl` in [`config.js`](config.js), set `firmName` (and optionally
   `contactEmail` / `contactPhone`), and commit to `main`.

"Anyone" only means anyone can *send* a submission to the script. Only your Google account can read
the sheet, the Drive folder and the emails.

If you change `Code.gs` later, use **Deploy > Manage deployments > Edit > New version** so the URL
stays the same.

## Sharing the form

Send clients the GitHub Pages link, e.g. on WhatsApp:

> Please fill in your company details here so we can track your ROC and GST deadlines:
> https://&lt;your-github-username&gt;.github.io/smallco-compliance/onboarding/

## When a submission arrives

You get an email with a link to the client's Drive folder. Download `submission.json` and run:

```bash
smallco-compliance intake submission.json            # writes clients/<company-name>/profile.toml + records.toml
smallco-compliance upcoming clients/<company-name>/profile.toml --days 365
```

`intake` re-checks the IDs, prints anything that looks wrong, and refuses to overwrite existing
files unless you pass `--force`. The `clients/` folder is in `.gitignore`: **never commit client
data to this public repository.** Keep it in a private repo or folder.

## Privacy notes

- The page has no analytics and loads only Google Fonts.
- The draft saved on the client's device is deleted when they send the form, or when they tap
  "Clear my answers from this device".
- A hidden honeypot field drops most spam bots. If you get spam anyway, redeploy the Apps Script
  (which gives a new URL) and update `config.js`.

## Developing

`engine.js` is a JavaScript port of the Python calendar. `rules-data.js` is generated from the TOML
rules; regenerate it after editing anything in `src/smallco_compliance/data/`:

```bash
python scripts/build_onboarding_data.py
pytest tests/test_onboarding_web.py   # needs Node; compares the JS and Python engines
```

Open the form locally with `python -m http.server -d web` and visit
http://localhost:8000/onboarding/.
