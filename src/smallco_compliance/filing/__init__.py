"""Filing preparation: turn a company's books into return files and form data.

GST: GSTR-1 and GSTR-3B from sales / purchase registers (see gst_report.prepare).
MCA: AOC-4, MGT-7A and DIR-3 KYC data packs from a company records file (see mca).

Nothing here submits a return. GST returns can only be filed through the portal or a licensed GST
Suvidha Provider, and MCA V3 has no public filing API; see docs/direct-filing.md.
"""
