# Reminders, filing status and late fees

## 1. Track what you have filed

Status is kept in `PROFILE.status.json` next to your profile, so `company.toml` gets
`company.status.json`. You can change the location with `--status`.

```bash
smallco-compliance mark-filed company.toml aoc-4-opc "FY 2025-26" --on 2026-09-20 --ref F12345678
smallco-compliance mark-filed company.toml gstr-3b-qrmp "Q2 FY 2026-27" --ref AA330...
smallco-compliance mark-filed company.toml gstr-3b-qrmp "Q2 FY 2026-27" --undo
```

The rule id and period are the ones printed by `upcoming` and `overdue`. Filed items drop out of
`upcoming`, `overdue` and the reminders.

If you start using the tool for an existing company, set `tracking_since = 2026-11-01` (or any
date) in the profile. Deadlines before that date are then not reported as overdue.

## 2. See what is overdue and what it costs

```bash
smallco-compliance overdue company.toml
```

This lists unfiled deadlines from the last 400 days, or from `tracking_since`, with an estimate of
the late fee so far. The estimates come from `src/smallco_compliance/data/penalties.toml`:

| Form | Estimate |
|---|---|
| GSTR-3B, GSTR-1 | Rs 50/day, capped at Rs 2,000 (turnover up to Rs 1.5 cr), Rs 5,000 (up to Rs 5 cr) or Rs 10,000 (above Rs 5 cr). GSTR-3B also carries 18% interest on late tax. |
| GSTR-4 | Rs 50/day, capped at Rs 2,000 |
| GSTR-9 | Rs 100 or 200/day, capped at 0.04% or 0.5% of turnover (!) |
| PMT-06, CMP-08 | No late fee; 18% interest (!) |
| AOC-4, MGT-7, MGT-7A, LLP Form 8 and 11 | Rs 100/day, no cap |
| DPT-3, ADT-1, MSME-1 | 2 to 12 times the normal filing fee, depending on the delay (!) |
| DIR-3 KYC | Rs 5,000 |
| INC-20A | Rs 50,000 penalty, plus amounts on officers (!) |

Items marked (!) are less certain. Nil returns have lower GST caps, and amnesty schemes are not
modelled. Treat these figures as a warning, not a bill. `overdue` exits with status 1 when
something is overdue, so scripts can act on it.

## 3. Calendar file

```bash
smallco-compliance ics company.toml --days 400 -o compliance.ics
```

Import the file into Google Calendar, Outlook or Apple Calendar. Each deadline is an all-day
event with alarms 7 days and 1 day before; change them with `--alarm 10 --alarm 2`. Event ids are
stable, so importing a newer file updates the events instead of duplicating them (most calendar
apps support this).

## 4. Daily reminders

`remind` is designed to run once a day. It sends one message that lists:

- deadlines due in exactly 7, 3, 1 or 0 days, and
- overdue items, on the first day late and then every 7 days.

```bash
smallco-compliance remind company.toml --dry-run                 # preview
smallco-compliance remind company.toml --channel email --channel whatsapp
```

Configure it in the profile:

```toml
[reminders]
days_before = [7, 3, 1, 0]
overdue_every_days = 7      # 0 = every run
include_optional = false    # e.g. IFF
email_to = ["founder@example.com"]
whatsapp_to = ["919800000000"]
```

Credentials are read only from environment variables:

| Channel | Variables |
|---|---|
| `email` | `SMTP_HOST`, `SMTP_PORT` (587 with STARTTLS, or 465 with SSL), `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM`, `REMINDER_EMAIL_TO` (comma-separated, if not in the profile) |
| `webhook` | `WEBHOOK_URL`. The JSON body has `text` (Slack, Google Chat), `content` (Discord) and structured `due_soon` / `overdue` lists (Zapier, n8n, Make) |
| `whatsapp` | `WHATSAPP_TOKEN`, `WHATSAPP_PHONE_NUMBER_ID`, `WHATSAPP_TO`, `WHATSAPP_TEMPLATE`, `WHATSAPP_TEMPLATE_LANG` |

For Gmail, use an [app password](https://support.google.com/accounts/answer/185833) with
`smtp.gmail.com:587`.

### WhatsApp

This channel uses the official WhatsApp Business Cloud API, which needs a Meta developer app and a
business phone number. WhatsApp only delivers free-form messages within 24 hours of the
recipient's last message to you. Scheduled reminders therefore need an approved **message
template** with one body variable, for example:

> Compliance reminder: {{1}}

Set `WHATSAPP_TEMPLATE` to the template's name. The digest is sent as that variable, joined
onto one line and cut to 1,000 characters. Without a template, a plain text message is sent,
which only arrives inside the 24-hour window.

## 5. Running it on a schedule

**GitHub Actions (no server needed).** Copy
[`templates/github-actions-reminders.yml`](../templates/github-actions-reminders.yml) into a
**private** repository that holds your `company.toml` and `company.status.json`, then add the
secrets it lists. It runs every day at 09:00 IST and also uploads a fresh `.ics` file as a build
artifact. After you file something, run `mark-filed` and commit the status file.

**Your own computer or server.** See [`templates/crontab.txt`](../templates/crontab.txt).
