# Preparing GST returns (GSTR-1, GSTR-3B)

`smallco-compliance gst prepare` turns a sales register and a purchase register (CSV, one row per
invoice line) into:

- `GSTR1_<GSTIN>_<MMYYYY>.json`: ready for the GST portal's **GSTR-1 > Prepare Offline > Upload**.
- `GSTR3B_<GSTIN>_<MMYYYY>.json`: GSTR-3B in the GSTN API layout (see "Known gaps").
- `GST_filing_pack_<MMYYYY>.md`: a summary, a box-by-box GSTR-3B worksheet, the cash to pay after
  using ITC, the problems found, and step-by-step upload and filing instructions.

```bash
smallco-compliance gst validate examples/pvt_ltd_regular.toml --sales examples/books/sales_2026-11.csv
smallco-compliance gst prepare  examples/pvt_ltd_regular.toml \
    --sales examples/books/sales_2026-11.csv --purchases examples/books/purchases_2026-11.csv \
    --period 2026-11 --out filings/
```

The profile needs `gst.gstin`. For a QRMP profile, `--period` can be any month of the quarter and
the whole quarter is prepared. Composition taxpayers (CMP-08 / GSTR-4) are not supported yet.

If any row has an **error**, no JSON is written: fix the CSV and run again. **Warnings** are things
to check but do not block.

## Sales register columns

Header names are case-insensitive. Only the first few are always needed.

| Column | Needed | Meaning |
|---|---|---|
| `invoice_no` | yes | Up to 16 characters. Rows with the same number are one document. |
| `invoice_date` | yes | `YYYY-MM-DD` or `DD-MM-YYYY`. |
| `taxable_value` | yes | Before GST, in rupees. Always positive, also for credit notes. |
| `gst_rate` | yes | 0, 0.1, 0.25, 1, 1.5, 3, 5, 6, 7.5, 12, 18, 28 or 40. |
| `hsn` | yes | HSN / SAC: 4+ digits up to Rs 5 crore turnover, 6+ above. |
| `uqc` | yes (goods) | Unit (NOS, KGS, ...). Defaults to NA for services (SAC 99...). |
| `place_of_supply` | usually | State name, code (`33`) or `33-Tamil Nadu`. Blank: the customer's GSTIN state, else your own state. |
| `customer_gstin` | B2B | Blank for unregistered customers. Checked for format and check digit. |
| `customer_name`, `description`, `quantity` | | For your reference and the HSN summary. |
| `doc_type` | | `invoice` (default), `credit_note`, `debit_note`. |
| `supply_type` | | `taxable` (default), `nil`, `exempt`, `non_gst`, `export`, `sez`. |
| `export_type` | exports / SEZ | `WPAY` (IGST paid) or `WOPAY` (under LUT / bond). |
| `shipping_bill_no`, `shipping_bill_date`, `port_code` | | Exports of goods. |
| `igst`, `cgst`, `sgst`, `cess` | | Leave blank to compute. If filled, checked against rate x value (Rs 1 tolerance) and the inter/intra-state split. |
| `reverse_charge` | | `Y` if the recipient pays tax under reverse charge. |
| `invoice_type` | | `DE` for deemed exports. |
| `status` | | `cancelled`: counted in Table 13, left out of everything else. |

## Purchase register columns

| Column | Meaning |
|---|---|
| `invoice_no`, `invoice_date`, `taxable_value`, `gst_rate` | As above. |
| `supplier_gstin`, `supplier_name` | GSTIN is needed for ITC on domestic purchases. |
| `place_of_supply` | Usually your own state. Decides inter/intra-state with the supplier's state. |
| `supply_type` | `taxable` (default), `nil`, `exempt`, `non_gst`, `composition` (go to Table 5). |
| `inward_type` | `domestic` (default), `import_goods`, `import_services`, `isd`. |
| `itc` | `eligible` (default), `blocked` (s.17(5): shown in 4A, reversed in 4B(1)), `ineligible` (4D(2)). |
| `reverse_charge` | `Y` for reverse-charge purchases (import of services is always reverse charge). |
| `igst`, `cgst`, `sgst`, `cess`, `doc_type` | As above. |

## What goes where

| Your row | GSTR-1 | GSTR-3B |
|---|---|---|
| Invoice to a GSTIN | Table 4 (b2b) | 3.1(a) |
| Unregistered, inter-state, invoice value over Rs 1 lakh | Table 5 (b2cl) | 3.1(a), 3.2 |
| Other unregistered | Table 7 (b2cs), by state and rate | 3.1(a), 3.2 if inter-state |
| Export / SEZ | Table 6A (exp) / Table 4 (SEWP, SEWOP) | 3.1(b) |
| Nil / exempt / non-GST | Table 8 (nil) | 3.1(c) / 3.1(e) |
| Credit / debit note to a GSTIN | Table 9B (cdnr) | nets 3.1(a) |
| Every line | Table 12 (HSN), split B2B / B2C | |
| Document counts | Table 13 (doc_issue) | |
| Purchase from a GSTIN | | 4A(5) |
| Import of goods / services, reverse charge | | 4A(1) / 4A(2) / 4A(3), and 3.1(d) for reverse charge |

The cash to pay uses ITC in the legal order (s.49, s.49A, Rule 88A): IGST credit first against
IGST and then wherever CGST or SGST credit falls short; CGST and SGST credit never cross; reverse
charge tax is always paid in cash.

## Known gaps (please check, and correct us)

GSTN has not published an official schema for the offline-upload JSON. The GSTR-1 layout follows
the keys the offline tool and the GSTN API use, as documented by accounting software vendors.

- The JSON `version` string is in `data/gst_codes.toml`; we have not confirmed the current one.
- GSTR-3B: the portal offers **Prepare Offline > Upload** for files from the GSTR-3B offline
  utility. We write the GSTN API layout, which we believe matches, but have not confirmed an
  upload. If it fails, type the worksheet values in, or import the CSV into the offline utility.
- Not generated: amendments (Tables 9A, 9C, 10, 11), advances (11A, 11B), CDNUR (notes to
  unregistered B2CL / export customers: you get a warning), e-commerce supplies (Tables 14, 15),
  IFF for QRMP months 1 and 2, PMT-06 amounts, GSTR-2B reconciliation.
- Exports are put in the B2C half of the HSN summary.
- Outward reverse-charge supplies are left out of GSTR-3B Table 3.1.

If the portal's error report shows a problem with a generated file, please open an issue with the
error text (remove GSTINs and amounts first).
