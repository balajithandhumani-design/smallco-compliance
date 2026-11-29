# smallco-compliance

Open-source toolkit that automates MCA/ROC and GST compliance for small Indian companies (OPC,
private limited, LLP), so founders depend far less on a CA for routine filings.

## Vision

Every small company in India files the same handful of returns every month, quarter and year. The
rules are public, but they are scattered across the Companies Act, the LLP Act, the CGST Act and a
stream of circulars, and they change. Today most founders pay a CA mainly to remember dates and
re-key numbers.

smallco-compliance aims to:

1. **Know what applies.** From a short company profile (entity type, incorporation date, turnover,
   GST scheme, state), work out exactly which filings a company owes.
2. **Know when.** Produce a dated calendar of every deadline, with reminders.
3. **Prepare the filing.** Generate the data and documents each form needs (financial statements,
   annual return details, GST summaries) from the company's books.
4. **File, or get as close as the government allows.** Use GSTN APIs via GSPs where possible, and
   produce ready-to-upload MCA V3 forms where direct filing is not open.
5. **Stay current.** Keep every rule as data with a citation, so that a change in law is a one-line
   pull request anyone can review.

A CA stays valuable for audits, certifications and judgment calls. This project takes away the
routine.

## What works today (v0.1)

- A **company profile** model: OPC, private limited, unlisted public, Section 8, LLP; incorporation
  date (including the 15-month first FY); turnover and paid-up capital (small company test);
  GST registration and scheme (regular, QRMP, composition) and state.
- A **rules-driven compliance calendar** covering:
  - MCA: INC-20A, ADT-1, AGM, AOC-4 (and the OPC variant), MGT-7 / MGT-7A (and the OPC variant),
    DPT-3, MSME-1, DIR-3 KYC, LLP Form 8, LLP Form 11.
  - GST: GSTR-1 (monthly and QRMP), IFF, GSTR-3B (monthly and QRMP with the state-wise 22nd/24th
    date), PMT-06, CMP-08, GSTR-4, GSTR-9, GSTR-9C.
- A **CLI** that prints upcoming deadlines.

## Filing preparation (v0.4, early)

- **GST**: `smallco-compliance gst prepare` turns a sales and a purchase register (CSV) into
  GSTR-1 JSON for the portal's offline upload, GSTR-3B figures box by box, the cash to pay after
  ITC set-off, and a step-by-step filing guide. Rows are checked first: GSTIN check digit, place of
  supply, IGST vs CGST/SGST split, rates, HSN digits. See [docs/filing-gst.md](docs/filing-gst.md).
- **MCA**: `smallco-compliance mca aoc4|mgt7a|dir3kyc` builds checked data packs for AOC-4, MGT-7A
  (OPC and small companies) and DIR-3 KYC from a company records file. See
  [docs/filing-mca.md](docs/filing-mca.md).
- **Submitting** returns directly is not possible yet: GST needs a licensed GSP connection and MCA
  V3 has no public API. [docs/direct-filing.md](docs/direct-filing.md) explains what it would take.

```bash
smallco-compliance gst prepare examples/pvt_ltd_regular.toml \
    --sales examples/books/sales_2026-11.csv --purchases examples/books/purchases_2026-11.csv \
    --period 2026-11
smallco-compliance mca aoc4 examples/opc_qrmp.toml --records examples/opc_records.toml --fy 2025-26
```

Rules live in TOML files in [`src/smallco_compliance/data/`](src/smallco_compliance/data/). See
[docs/rules.md](docs/rules.md) for the format, and for **the deadlines we are not fully sure of**:
those are marked `(!)` in the output.

> **Not legal advice.** Dates are statutory defaults and do not include government extensions or
> holidays. Check the MCA and GST portals before you rely on a date.

## Quick start

Requires Python 3.11+.

```bash
pip install -e ".[dev]"
smallco-compliance upcoming examples/opc_qrmp.toml --days 90
```

```
Example Ventures (OPC) Private Limited (opc): deadlines 2026-11-29 to +90 days

Due         In   Auth  Form               Period         Check
----------  ---  ----  -----------------  -------------  -----
2026-11-29  0d   MCA   MGT-7A (OPC)       FY 2025-26     (!)
2026-12-13  14d  GST   IFF [optional]     Nov 2026
2026-12-25  26d  GST   PMT-06             Nov 2026
2026-12-31  32d  GST   GSTR-9 [optional]  FY 2025-26     (!)
2027-01-13  45d  GST   GSTR-1             Q3 FY 2026-27
2027-01-22  54d  GST   GSTR-3B            Q3 FY 2026-27
...
```

Other commands:

```bash
smallco-compliance upcoming PROFILE.toml --from 2027-04-01 --days 365 --json
smallco-compliance check PROFILE.toml     # how the profile is classified, which rules apply
smallco-compliance rules --authority MCA  # every bundled rule
```

### Writing a profile

```toml
name = "Example Tech Private Limited"
entity_type = "private_limited"   # opc | private_limited | public_unlisted | section8 | llp
incorporation_date = 2023-02-10
paid_up_capital_inr = 1000000
turnover_inr = 32000000
has_loans_or_deposits = true      # turns on DPT-3
has_msme_dues = true              # turns on MSME-1
auditor_appointed_at_next_agm = false  # turns on ADT-1
dir3_kyc_last_fy = "2025-26"

[agm_dates]                        # optional; otherwise the last permissible date is assumed
"2025-26" = 2026-09-25

[gst]
registered = true
scheme = "regular"                 # regular | qrmp | composition
state = "Karnataka"
registration_date = 2023-03-01
```

More in [`examples/`](examples/).

## Roadmap

- [x] **v0.1 Calendar.** Profile model, MCA and GST rules as data, CLI, tests.
- [ ] **v0.2 Reminders.** Scheduled runs (GitHub Actions cron or a local cron), email / calendar
      (.ics) / WhatsApp reminders, a "what's overdue" view, late fee and interest estimates.
- [ ] **v0.3 More obligations.** TDS/TCS returns and payments, advance tax and ITR, PF/ESI,
      professional tax, event-based MCA forms (DIR-12, INC-22, SH-7, PAS-3, MGT-14), board
      meeting cadence, government due-date extensions as data.
- [~] **v0.4 Filing prep.** Done: GSTR-1 / 3B from CSV, AOC-4, MGT-7A, DIR-3 KYC packs. Next:
      Tally / Zoho Books import, GSTR-2B reconciliation, CDNUR and amendments, board resolutions
      and AGM notices.
- [ ] **v0.5 Filing.** GST filing through a GSP API (filing adapter, bring-your-own GSP
      credentials), filing status tracking. See docs/direct-filing.md.
- [ ] A simple web UI for non-technical founders.

## Contributing

Corrections to rules are the most valuable contribution. Every rule needs a `law` citation; add a
`source` link and set `confidence = "verify"` if you are not certain. Run `pytest` before opening
a pull request.

Related projects we learned from (no code copied):
[resilient-tech/india-compliance](https://github.com/resilient-tech/india-compliance) (GST for
ERPNext, GPL-3.0) and
[parinshahAIbuilder/indian-compliance-calendar](https://github.com/parinshahAIbuilder/indian-compliance-calendar)
(MCA calendar, MIT).

## License

MIT
