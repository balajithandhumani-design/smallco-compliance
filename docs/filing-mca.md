# Preparing MCA forms (AOC-4, MGT-7A, DIR-3 KYC)

MCA V3 forms are web forms on the MCA portal and there is no public filing API. So
`smallco-compliance mca` prepares everything the form asks for, checks it, and lays it out
section by section, with the attachments list, signatories, due date and filing steps.

```bash
smallco-compliance mca aoc4    examples/opc_qrmp.toml --records examples/opc_records.toml --fy 2025-26
smallco-compliance mca mgt7a   examples/opc_qrmp.toml --records examples/opc_records.toml --fy 2025-26
smallco-compliance mca dir3kyc examples/opc_qrmp.toml --records examples/opc_records.toml
```

Each writes `<FORM>.md` (a checklist to work from) and `<FORM>.json` (the same data for other
tools) into `./filings` (change with `--out`).

## The records file

A TOML file with the facts the forms need: CIN, PAN, registered office, share capital, directors
(DIN, PAN, KYC year, DSC expiry), members, the OPC nominee, the auditor, board meetings, and
Schedule III figures per financial year. See [`examples/opc_records.toml`](../examples/opc_records.toml).
It contains personal data: keep it out of public repositories.

## What is checked

- **AOC-4**: balance sheet balances; share capital matches issued shares x face value; revenue
  matches the profile turnover; an auditor exists (every company is audited); XBRL thresholds; OPC
  and small company relaxations (no cash flow statement, abridged board's report, sole-director
  signature for an OPC). Due date from the calendar rules (OPC: 180 days from FY end; others: 30
  days from the AGM).
- **MGT-7A / MGT-7**: chooses MGT-7A for OPCs and small companies; members' shares add up to the
  issued shares; an OPC has one member and a nominee; minimum directors; DIN format; resident
  director; board meeting frequency (s.173). Due date: OPC 29 November in practice (see the rule note in mca.toml); others
  60 days from the AGM.
- **DIR-3 KYC**: each active director's next due date on the three-year cycle, DSC expiry before
  the due date, DIN and PAN format, and the documents needed.

## Not covered yet

AOC-4 XBRL and CFS, LLP Form 8 and 11, ADT-1, DPT-3, MSME-1, board resolutions, AGM notices, and
the board's report itself. Uncertain points are listed at the end of each generated pack.
