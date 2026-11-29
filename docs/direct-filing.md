# Direct filing: what it would take

Today smallco-compliance **prepares** returns and the company uploads and files them on the
government portals. This note covers what it would take to **submit** them from the tool.
Researched 29 Nov 2026 from secondary sources (vendor and tax-publisher articles, listed at the
end), not GSTN or MCA primary text. Check before acting on it.

## GST

Only the portal, or software connected through a **GST Suvidha Provider (GSP)**, can talk to the
GST system. There are two roles:

- **GSP**: licensed by GSTN, holds the API connection to the GST system and handles
  authentication. It signs a contract with GSTN and gets a licence key.
- **ASP (Application Service Provider)**: builds the taxpayer-facing software. An ASP cannot reach
  the GST system on its own; it must connect through a GSP (a company can be both).

### Option A: become a GSP (not realistic for this project)

The published criteria (from the original GSP selection rounds; may be out of date) asked for a
company registered in India in IT/ITES/BFSI with at least Rs 5 crore capital and Rs 10 crore
average turnover (relaxed later to Rs 2 crore / Rs 5 crore), demonstrated filing and
reconciliation capability, capacity for a lakh transactions a month, and servers in India.

### Option B: become an ASP on an existing GSP (realistic)

1. A legal entity (company or LLP) signs an ASP agreement with a GSP. Fees are not public; GSPs
   usually charge per GSTIN or per API call. We would compare two or three GSPs.
2. Build against the GSP's sandbox, then pass its review (GSPs typically ask for a security audit
   and data stored in India).
3. Each taxpayer, once per GSTIN: GST portal > My Profile > **Manage API Access** > enable, pick
   the GSP and ASP, set a duration. The software then asks for an OTP (sent to the registered
   mobile and email) to open a session token that lasts for that duration.
4. Filing still needs the authorised signatory's **EVC OTP or DSC** for each return. So the best
   case is "review and enter one OTP", not zero touch. That is still a big step from today.

Since 2025 GSTN sends the taxpayer an SMS and email whenever an ASP gets access, and the portal
shows access logs and lets the taxpayer revoke a token.

### What it means for an open-source tool

- GSP client credentials cannot sit in a public repo. Either **someone runs a hosted service**
  that holds them (that operator is the ASP and carries the contract, security and data-protection
  duties, including the DPDP Act 2023), or **each user brings their own** GSP/ASP account and
  plugs its keys in locally.
- The code can support both through a small **filing adapter** interface (save GSTR-1, file with
  EVC, fetch GSTR-2B, check status), with one adapter per GSP. The return JSON this tool already
  builds is in the same layout the GSP APIs take, so preparation work carries over.
- Fetching **GSTR-2B** through the same connection would also let us reconcile ITC automatically,
  which is the most common reason a 3B goes wrong.

## MCA

MCA V3 has **no public API** for filing. Forms are web forms filled on mca.gov.in and signed with
DSCs. Automating the browser is possible in principle but fragile (captchas, layout changes, DSC
signing through a local signer utility) and likely against the portal's terms. We do not plan to
do it. The realistic goal is what this tool now does: every value and attachment ready, so the
filing takes one sitting. Note that the accounts themselves must still be audited by a CA.

## Suggested path

1. Ship filing **preparation** (this release) and get real uploads tested, so the JSON format
   is confirmed against the portal.
2. Add the filing adapter interface and a "bring your own GSP credentials" mode.
3. Decide whether to run a hosted service. That needs an entity to sign as ASP, a security audit,
   and a privacy policy; it is a business decision more than a code one.

## Sources

- Tally, ASP vs GSP in GST: https://tallysolutions.com/gst/asp-vs-gsp-in-gst-what-is-the-difference-and-how-do-they-work-together/
- Tally, GST ASP consent: https://tallysolutions.com/gst/gst-asp-consent-what-is-it-and-how-will-it-work-for-taxpayers/
- Taxmann, GSTN OTP alerts and access controls for ASP data use (GSTN advisory of 17 Jun 2025): https://www.taxmann.com/post/blog/gstn-to-launch-otp-alerts-and-access-controls-for-asp-data-use
- IndiaFilings, GST Suvidha Provider: https://www.indiafilings.com/learn/gst-suvidha-provider-gsp
- Tally, uploading GSTR-3B JSON: https://help.tallysolutions.com/upload-json-file-gstr-3b/
