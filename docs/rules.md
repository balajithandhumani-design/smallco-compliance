# Rules: format and open questions

All compliance knowledge lives in TOML files under `src/smallco_compliance/data/`, so updating a
deadline is a data change, not a code change.

| File | Contents |
|---|---|
| `mca.toml` | MCA/ROC forms (Companies Act 2013, LLP Act 2008) |
| `gst.toml` | GST returns and payments |
| `thresholds.toml` | Small company limits, QRMP and composition turnover limits |
| `gst_states.toml` | State categories for the QRMP GSTR-3B date, composition special states |
| `penalties.toml` | Late fee rules used by `overdue` and reminders (format in the file header) |

## Rule fields

```toml
[[rule]]
id = "aoc-4-opc"                 # unique, kebab-case
form = "AOC-4 (OPC)"             # what the user files
title = "Filing of financial statements (One Person Company)"
authority = "MCA"                # MCA | GST
law = "Companies Act 2013, s.137(1) first proviso"
entity_types = ["opc"]           # opc | private_limited | public_unlisted | section8 | llp  (empty = all)
frequency = "annual"             # once | monthly | quarterly | half_yearly | annual | triennial
due = { anchor = "fy_end", offset_days = 180 }
confidence = "high"              # high | verify
notes = "..."
source = "https://..."           # optional
```

Optional applicability fields:

- `gst_schemes = ["regular", "qrmp", "composition"]`: required for GST rules; only GST-registered profiles on these schemes.
- `requires = ["has_loans_or_deposits"]`: profile flags that must all be true.
- `small_company = true | false`: only companies that are (or are not) small companies.
- `turnover_above = 50000000`: only when turnover exceeds this many rupees.
- `optional = true`, or `optional_at_or_below_turnover = 20000000`: the filing is shown but marked optional.
- `quarter_months = [1, 2]`: for monthly rules, only these months of each quarter (PMT-06, IFF).
- `done_when_agm_held = true`: the deadline disappears once `agm_dates` records the AGM for that FY.

### Due dates

`anchor` is the date the deadline counts from:

| anchor | meaning |
|---|---|
| `incorporation` | date of incorporation (with `frequency = "once"`) |
| `period_end` | last day of the month, quarter or half-year being reported |
| `fy_end` | 31 March of the FY being reported |
| `agm` | the AGM date from the profile, else the last permissible AGM date |
| `agm_deadline` | the last permissible AGM date (30 Sep; 31 Dec for a first AGM) |
| `kyc_cycle` | end of every third FY after `dir3_kyc_last_fy` |

Then either `offset_days = N`, or `months = N, day = D` (D is a day number, clamped to the
month length, or `"last"`). `day_by_state_category = { X = 22, Y = 24 }` picks the day from the
profile's GST state.

## Deadlines we are not fully sure of

These rules carry `confidence = "verify"` and show `(!)` in the CLI. Please open an issue or PR
with a citation if you can settle any of them.

1. **DIR-3 KYC (new triennial regime).** G.S.R. 943(E) of 31 Dec 2025, effective 31 Mar 2026,
   moved director KYC from every year (30 Sep) to once every three FYs (30 Jun). Directors who
   filed in FY 2025-26 are next due 30 Jun 2028. How the cycle is counted for DINs allotted after
   the change is not clear from the secondary sources we read; the code counts three FYs from
   `dir3_kyc_last_fy`. Event-based updates (mobile, email, address) within 30 days are not
   modelled yet.
2. **MGT-7A for OPCs.** OPCs hold no AGM; we use 60 days from 30 Sep (29 Nov), which is common
   practice. Some compute it from the date the accounts were adopted.
3. **ADT-1 for the first auditor.** Shown as incorporation + 45 days. Whether ADT-1 is required
   for the first auditor is debated; most practitioners file it.
4. **GSTR-4.** 30 June from FY 2024-25 (Notification 12/2024-CT); earlier it was 30 April.
5. **GSTR-9 below Rs 2 crore.** Exempted year by year by notification. We mark it optional at or
   below Rs 2 crore; check that the exemption was notified for the year.

## Known limitations

- Statutory dates only. Extensions by MCA circular or CBIC notification, weekends and holidays are
  not applied.
- The financial year is assumed to be 1 April to 31 March (the Companies Act default).
- Small company status uses the current turnover and paid-up capital, not last year's audited figures.
- Not yet covered: TDS/TCS, income tax, PF/ESI, professional tax, board meeting frequency,
  event-based forms (DIR-12, INC-22, SH-7, PAS-3, MGT-14), CSR-2, MGT-15, LLP Form 3/4.
