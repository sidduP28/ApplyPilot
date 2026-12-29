# ApplyPilot

ApplyPilot is a Flask app for tracking job applications. Keep a record of the résumé you sent, see how each application progressed, and compare interview rates across résumé versions.

## Features

- Search and filter applications in a table or follow them on a Kanban board.
- Track stage changes from Saved through Applied, Interview, Offer, Rejected, or Withdrawn.
- Save résumé versions with optional PDF uploads up to 5 MB. Download a PDF or delete an unused version. Versions linked to applications must be unlinked first.
- Review application totals, current status, and résumé performance.
- Edit your profile, replace your photo, and verify sign-in and account changes by email.

## Run locally

You need Git, Python with `venv` and `pip`, and a Gmail account that can send verification codes. The project was tested with Python 3.14 and uses SQLite, so you do not need a separate database server.

### 1. Prepare the sender mailbox

Enable 2-Step Verification on the sending Google account and [create a Gmail app password](https://myaccount.google.com/apppasswords) for ApplyPilot. Keep it private. The app prompts for this password when it starts. Use the app password in that prompt, never your normal Google password.

Every registration and login requires an email code. The sender is the mailbox the server uses to deliver those codes. You can register a user with any inbox you can access.

### 2. Clone, install, and start

**Windows PowerShell**

```powershell
git clone https://github.com/sidduP28/ApplyPilot.git
cd ApplyPilot
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

If Windows does not recognize `py`, use `python -m venv .venv` instead.

**macOS or Linux**

```bash
git clone https://github.com/sidduP28/ApplyPilot.git
cd ApplyPilot
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python app.py
```

Both examples call the virtual environment's Python directly, so activation is optional. If you already cloned the repository, start in its root directory and skip the clone and change-directory commands.

### 3. Open the app

1. Enter the Gmail sender address and app password at the terminal prompts. The password stays hidden as you type.
2. Open [http://127.0.0.1:5000](http://127.0.0.1:5000) in your browser.
3. Select **Register**, choose a password of at least 12 characters, and enter the six-digit code sent to your inbox. The code expires in 10 minutes.
4. Add a company and a résumé version, then create your first application. Open **Analytics** to see the results.

Press `Ctrl+C` in the terminal to stop the server. To run it again, repeat only the final Python command for your platform. Starting with `app.py` creates any missing database tables.

## Configuration

You can supply the following environment variables through your shell or hosting platform. The program reads them from the process environment.

| Variable | Purpose |
| --- | --- |
| `SMTP_USER` | Gmail sender address. |
| `SMTP_PASSWORD` | Gmail app password for that sender. |
| `SECRET_KEY` | Private, stable Flask signing key. If omitted, the app generates a new key at startup, invalidating earlier sessions and pending codes on restart. |

If either mail setting is missing, an interactive terminal prompts for both. The server connects to Gmail over SMTP with TLS on port 465. For a delivery error, check the sender address, app password, and network access. If a code is missing, check spam and wait a minute before starting again.

## Project layout

| Path | What it does |
| --- | --- |
| `app.py` | Flask routes, account workflows, application tracking, analytics, and startup |
| `models.py` | SQLAlchemy models and relationships |
| `verification.py` | Email codes, Gmail delivery, address validation, and Pillow photo resizing |
| `templates/` | Jinja pages and reusable interface elements |
| `static/style.css` | Layout and styling |
| `requirements.txt` | Python dependencies |

## Local data

SQLite stores accounts, applications, uploaded PDFs, and profile photo bytes in `instance/job.db`. The database, backups, and local credentials are excluded from Git. Keep database backups private. Use the built-in Flask server for local development only.
