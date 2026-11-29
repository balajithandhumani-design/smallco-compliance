/*
 * smallco-compliance onboarding engine (browser + Node).
 *
 * - ID validators (CIN, LLPIN, GSTIN with check character, DIN/DPIN, PAN, mobile, email)
 * - A port of the Python deadline engine (src/smallco_compliance/schedule.py, rules.py, fy.py),
 *   driven by the same TOML rules, exported to rules-data.js by scripts/build_onboarding_data.py.
 * - A small TOML writer for profile.toml / records.toml downloads.
 *
 * tests/test_onboarding_web.py runs this file under Node and checks that it gives the same
 * deadlines as the Python engine, so keep the two in step.
 */
(function (root) {
  "use strict";

  const data = () => root.SMALLCO_DATA;

  // ---- dates (UTC, so no time-zone drift) ------------------------------

  function D(y, m, d) { return new Date(Date.UTC(y, m - 1, d)); }
  function parseISO(s) {
    if (!s) return null;
    if (s instanceof Date) return s;
    const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(s).trim());
    if (!m) return null;
    const d = D(+m[1], +m[2], +m[3]);
    return d.getUTCMonth() + 1 === +m[2] ? d : null; // reject 2026-02-31
  }
  function iso(d) { return d.toISOString().slice(0, 10); }
  const Y = (d) => d.getUTCFullYear();
  const M = (d) => d.getUTCMonth() + 1;
  function daysInMonth(y, m) { return new Date(Date.UTC(y, m, 0)).getUTCDate(); }
  function addDays(d, n) { return new Date(d.getTime() + n * 86400000); }
  function addMonths(d, months, day) {
    const m0 = d.getUTCMonth() + months;
    const year = Y(d) + Math.floor(m0 / 12);
    const month = ((m0 % 12) + 12) % 12 + 1;
    const last = daysInMonth(year, month);
    if (day === undefined || day === null) day = d.getUTCDate();
    if (day === "last") day = last;
    return D(year, month, Math.min(parseInt(day, 10), last));
  }
  function monthEnd(y, m) { return D(y, m, daysInMonth(y, m)); }
  const pmod = (a, n) => ((a % n) + n) % n;
  const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

  // ---- financial years -------------------------------------------------

  function fy(start, end) {
    return { start, end, label: `${Y(end) - 1}-${String(Y(end)).slice(-2)}` };
  }
  const fyStandard = (sy) => fy(D(sy, 4, 1), D(sy + 1, 3, 31));
  const fyContaining = (d) => fyStandard(M(d) >= 4 ? Y(d) : Y(d) - 1);
  function fyFirstFor(inc) {
    let f = fyContaining(inc);
    if (M(inc) <= 3) f = fyStandard(Y(f.start) + 1); // s.2(41): up to 15-month first FY
    return fy(inc, f.end);
  }
  const fyEq = (a, b) => iso(a.start) === iso(b.start) && iso(a.end) === iso(b.end);
  const parseFyLabel = (s) => parseInt(String(s).split("-")[0], 10);

  /** The FY that most recently closed on or before `today` (e.g. "2025-26" on 29 Nov 2026). */
  function lastClosedFy(today) {
    const cur = fyContaining(today || new Date());
    return fyStandard(Y(cur.start) - 1);
  }

  // ---- profile helpers -------------------------------------------------

  function norm(p) {
    // Accepts the profile dict produced by buildProfile (dates as ISO strings).
    const gst = Object.assign({ registered: false, scheme: "regular" }, p.gst || {});
    const agm = {};
    for (const [k, v] of Object.entries(p.agm_dates || {})) agm[k] = parseISO(v);
    return Object.assign(
      {
        turnover_inr: 0, paid_up_capital_inr: 0, has_loans_or_deposits: false, has_msme_dues: false,
        auditor_appointed_at_next_agm: false, is_holding_or_subsidiary: false, dir3_kyc_last_fy: null,
      },
      p,
      {
        incorporation_date: parseISO(p.incorporation_date),
        gst: Object.assign(gst, { registration_date: parseISO(gst.registration_date) }),
        agm_dates: agm,
      }
    );
  }

  function stateCategory(p) {
    if (!p.gst.state) return null;
    const wanted = p.gst.state.trim().toLowerCase();
    for (const cat of ["X", "Y"]) {
      if (data().gst_states[cat].some((s) => s.toLowerCase() === wanted)) return cat;
    }
    return null;
  }

  function isSmallCompany(p) {
    if (p.entity_type !== "private_limited" || p.is_holding_or_subsidiary) return false;
    const t = data().thresholds.small_company;
    return p.paid_up_capital_inr <= t.max_paid_up_capital && p.turnover_inr <= t.max_turnover;
  }

  function warnings(p) {
    p = p.gst && p.gst.registration_date instanceof Date ? p : norm(p);
    const out = [];
    const t = data().thresholds.gst;
    if (p.gst.registered) {
      if (p.gst.scheme === "qrmp" && p.turnover_inr > t.qrmp_max_turnover)
        out.push("QRMP is only available up to Rs 5 crore aggregate turnover; you may need to file monthly.");
      if (p.gst.scheme === "composition") {
        const special = p.gst.state && data().gst_states.composition_special
          .some((s) => s.toLowerCase() === p.gst.state.trim().toLowerCase());
        const limit = special ? t.composition_max_turnover_special : t.composition_max_turnover;
        if (p.turnover_inr > limit)
          out.push(`Turnover exceeds the composition limit of Rs ${limit.toLocaleString("en-US")}; check eligibility.`);
      }
      if (p.gst.scheme === "qrmp" && stateCategory(p) === null)
        out.push("GST state not set or not recognised; QRMP GSTR-3B date assumed to be the 22nd.");
    }
    if (!p.dir3_kyc_last_fy)
      out.push("dir3_kyc_last_fy not set; DIR-3 KYC assumed next due 30 June 2028 (filers of FY 2025-26).");
    return out;
  }

  // ---- rules -----------------------------------------------------------

  function appliesTo(r, p) {
    if (r.entity_types && r.entity_types.length && !r.entity_types.includes(p.entity_type)) return false;
    if (r.authority === "GST" && (!p.gst.registered || !r.gst_schemes.includes(p.gst.scheme))) return false;
    if (r.small_company !== undefined && r.small_company !== null && isSmallCompany(p) !== r.small_company) return false;
    if (r.turnover_above !== undefined && r.turnover_above !== null && p.turnover_inr <= r.turnover_above) return false;
    return (r.requires || []).every((flag) => Boolean(p[flag]));
  }

  function isOptionalFor(r, p) {
    if (r.optional) return true;
    const lim = r.optional_at_or_below_turnover;
    return lim !== undefined && lim !== null && p.turnover_inr <= lim;
  }

  function applyOffset(anchor, due, p) {
    if ("offset_days" in due) return addDays(anchor, due.offset_days);
    if ("months" in due) {
      let day = "day" in due ? due.day : "last";
      if (due.day_by_state_category) {
        const cat = stateCategory(p);
        if (cat !== null && cat in due.day_by_state_category) day = due.day_by_state_category[cat];
      }
      return addMonths(anchor, due.months, day);
    }
    return anchor;
  }

  const agmDeadline = (f, first) => addMonths(f.end, first ? 9 : 6, "last");

  function periodLabel(freq, start, f) {
    if (freq === "monthly") return `${MONTHS[M(start) - 1]} ${Y(start)}`;
    if (freq === "quarterly") return `Q${Math.floor(pmod(M(start) - 4, 12) / 3) + 1} FY ${f.label}`;
    return `${M(start) === 4 ? "H1" : "H2"} FY ${f.label}`;
  }

  function* calendarPeriods(freq, start, until) {
    const size = { monthly: 1, quarterly: 3, half_yearly: 6 }[freq];
    let cursor = fyContaining(start).start;
    while (cursor <= until) {
      const e0 = addMonths(cursor, size - 1);
      const end = monthEnd(Y(e0), M(e0));
      if (end >= start) yield { start: cursor, end, label: periodLabel(freq, cursor, fyContaining(cursor)) };
      cursor = addMonths(cursor, size, 1);
    }
  }

  function* financialYears(p, until) {
    let f = fyFirstFor(p.incorporation_date);
    while (f.start <= until) { yield f; f = fyStandard(Y(f.end)); }
  }

  function annualAnchor(anchor, f, p) {
    if (anchor === "fy_end" || anchor === "period_end") return [f.end, ""];
    const first = fyEq(f, fyFirstFor(p.incorporation_date));
    if (anchor === "agm_deadline") return [agmDeadline(f, first), ""];
    if (anchor === "agm") {
      const actual = p.agm_dates[f.label];
      if (actual) return [actual, ""];
      return [agmDeadline(f, first), "AGM date not set; last permissible AGM date assumed"];
    }
    throw new Error(`anchor ${anchor} is not valid for annual rules`);
  }

  function* occurrences(r, p, until) {
    const optional = isOptionalFor(r, p);
    const anchor = r.due.anchor;
    let assumption = "";
    if (r.due.day_by_state_category && stateCategory(p) === null)
      assumption = "GST state unknown; earliest state due date used";
    const mk = (due, period, note) => ({ rule: r, due_date: due, period, optional, assumption: note || "" });

    if (r.frequency === "once") { yield mk(applyOffset(p.incorporation_date, r.due, p), "one-time", assumption); return; }

    if (r.frequency === "triennial") {
      const last = p.dir3_kyc_last_fy ? parseFyLabel(p.dir3_kyc_last_fy) : 2025;
      if (!p.dir3_kyc_last_fy) assumption = "last KYC assumed in FY 2025-26";
      for (let s = last + 3; D(s, 4, 1) <= until; s += 3) {
        const f = fyStandard(s - 1);
        yield mk(applyOffset(f.end, r.due, p), `FY ${f.label}`, assumption);
      }
      return;
    }

    if (r.frequency === "annual") {
      const gstStart = r.authority === "GST" ? p.gst.registration_date : null;
      for (const f of financialYears(p, until)) {
        if (gstStart && f.end < gstStart) continue;
        if (r.done_when_agm_held && f.label in p.agm_dates) continue;
        const [base, note] = annualAnchor(anchor, f, p);
        yield mk(applyOffset(base, r.due, p), `FY ${f.label}`, note || assumption);
      }
      return;
    }

    let start = p.incorporation_date;
    if (r.authority === "GST" && p.gst.registration_date) start = p.gst.registration_date;
    for (const per of calendarPeriods(r.frequency, start, until)) {
      if (r.quarter_months && r.quarter_months.length && !r.quarter_months.includes(pmod(M(per.start) - 4, 3) + 1)) continue;
      yield mk(applyOffset(per.end, r.due, p), per.label, assumption);
    }
  }

  /** Deadlines with a due date in [start, end] (Date or ISO string), sorted like the Python engine. */
  function deadlines(profile, start, end) {
    const p = norm(profile);
    start = parseISO(start); end = parseISO(end);
    const out = [];
    for (const r of data().rules) {
      if (!appliesTo(r, p)) continue;
      for (const dl of occurrences(r, p, end)) if (dl.due_date >= start && dl.due_date <= end) out.push(dl);
    }
    const key = (d) => [iso(d.due_date), d.rule.authority, d.rule.form];
    out.sort((a, b) => {
      const ka = key(a), kb = key(b);
      for (let i = 0; i < 3; i++) if (ka[i] !== kb[i]) return ka[i] < kb[i] ? -1 : 1;
      return 0;
    });
    return out;
  }

  // ---- ID validation ---------------------------------------------------

  const GST_STATE_CODES = {
    "01": "Jammu and Kashmir", "02": "Himachal Pradesh", "03": "Punjab", "04": "Chandigarh",
    "05": "Uttarakhand", "06": "Haryana", "07": "Delhi", "08": "Rajasthan", "09": "Uttar Pradesh",
    "10": "Bihar", "11": "Sikkim", "12": "Arunachal Pradesh", "13": "Nagaland", "14": "Manipur",
    "15": "Mizoram", "16": "Tripura", "17": "Meghalaya", "18": "Assam", "19": "West Bengal",
    "20": "Jharkhand", "21": "Odisha", "22": "Chhattisgarh", "23": "Madhya Pradesh", "24": "Gujarat",
    "25": "Daman and Diu", "26": "Dadra and Nagar Haveli and Daman and Diu", "27": "Maharashtra",
    "29": "Karnataka", "30": "Goa", "31": "Lakshadweep", "32": "Kerala", "33": "Tamil Nadu",
    "34": "Puducherry", "35": "Andaman and Nicobar Islands", "36": "Telangana", "37": "Andhra Pradesh",
    "38": "Ladakh", "97": "Other Territory",
  };
  const STATES = Object.values(GST_STATE_CODES).filter((s) => s !== "Daman and Diu" && s !== "Other Territory").sort();

  const CIN_TYPE = { opc: ["OPC"], private_limited: ["PTC"], public_unlisted: ["PLC"], section8: ["NPL"] };
  const CIN_TYPE_NAMES = {
    OPC: "one person company", PTC: "private limited company", PLC: "public limited company",
    NPL: "Section 8 (not-for-profit) company", GOI: "government company", SGC: "state government company",
    FLC: "financial lease company", GAP: "general association (public)", GAT: "general association (private)",
    ULL: "public company with unlimited liability", ULT: "private company with unlimited liability",
    FTC: "subsidiary of a foreign company",
  };

  const clean = (s) => String(s || "").trim().toUpperCase().replace(/\s+/g, "");

  /** Returns {ok, error?, warning?, parts?} for a CIN, checked against the chosen entity type. */
  function checkCIN(value, entityType, incYear) {
    const v = clean(value);
    const m = /^([LU])(\d{5})([A-Z]{2})(\d{4})([A-Z]{3})(\d{6})$/.exec(v);
    if (!m) return { ok: false, error: "A CIN has 21 characters, like U62099TN2024PTC170001. Copy it from your Certificate of Incorporation." };
    const [, listing, nic, state, year, type, serial] = m;
    if (!(type in CIN_TYPE_NAMES)) return { ok: false, error: `"${type}" is not a company type code used in CINs.` };
    const parts = { listing, nic, state, year, type, serial };
    const want = CIN_TYPE[entityType];
    if (want && !want.includes(type))
      return { ok: false, parts, error: `This CIN is for a ${CIN_TYPE_NAMES[type]} (${type}), but you chose a different company type above.` };
    if (listing === "L") return { ok: true, parts, warning: "This CIN is for a listed company. This form is built for unlisted companies; listed-company filings are not covered." };
    if (incYear && +year !== +incYear) return { ok: true, parts, warning: `The CIN says the company was registered in ${year}, but the incorporation date says ${incYear}. Please check both.` };
    return { ok: true, parts };
  }

  function checkLLPIN(value) {
    const v = clean(value);
    if (/^[A-Z]{3}-\d{4}$/.test(v)) return { ok: true };
    return { ok: false, error: "An LLPIN looks like AAB-1234: three letters, a hyphen, four digits." };
  }

  const GST_CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ";
  function gstinCheckChar(first14) {
    let total = 0;
    for (let i = 0; i < 14; i++) {
      const product = GST_CHARS.indexOf(first14[i]) * (i % 2 ? 2 : 1);
      total += Math.floor(product / 36) + (product % 36);
    }
    return GST_CHARS[(36 - (total % 36)) % 36];
  }
  function checkGSTIN(value, pan) {
    const v = clean(value);
    if (v.length !== 15) return { ok: false, error: "A GSTIN has 15 characters, like 33AABCE1234F1ZC." };
    if (!/^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z][A-Z0-9][0-9A-Z]$/.test(v))
      return { ok: false, error: "This doesn't look like a GSTIN: 2-digit state code, the 10-character PAN, then 3 more characters." };
    const state = GST_STATE_CODES[v.slice(0, 2)];
    if (!state) return { ok: false, error: `${v.slice(0, 2)} is not a GST state code.` };
    if (gstinCheckChar(v.slice(0, 14)) !== v[14]) return { ok: false, error: "The last character doesn't match the rest of the GSTIN, so there is probably a typo." };
    const res = { ok: true, state, pan: v.slice(2, 12) };
    if (pan && clean(pan) && clean(pan) !== res.pan) res.warning = `This GSTIN belongs to PAN ${res.pan}, which is not the company PAN you entered.`;
    return res;
  }

  function checkPAN(value, kind) {
    const v = clean(value);
    if (!/^[A-Z]{5}\d{4}[A-Z]$/.test(v)) return { ok: false, error: "A PAN has 10 characters: 5 letters, 4 digits, 1 letter (ABCDE1234F)." };
    // 4th character is the holder type: C = company, F = firm/LLP, P = individual.
    const want = { company: "C", llp: "F", person: "P" }[kind];
    if (want && v[3] !== want) {
      const what = { company: "a company", llp: "an LLP", person: "an individual" }[kind];
      return { ok: true, warning: `The 4th character of ${what}'s PAN is usually "${want}". Please check it.` };
    }
    return { ok: true };
  }

  function checkDIN(value) {
    const v = clean(value);
    if (/^\d{8}$/.test(v)) return { ok: true };
    return { ok: false, error: "A DIN (or DPIN) is 8 digits, like 01234567. It's on the DIN allotment letter and on the MCA website." };
  }

  function checkEmail(value) {
    return /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(String(value || "").trim())
      ? { ok: true } : { ok: false, error: "Enter an email address like name@example.com." };
  }

  /** Indian mobile numbers; returns the normalised international form 91XXXXXXXXXX. */
  function checkMobile(value) {
    let v = String(value || "").replace(/[\s\-()]/g, "");
    v = v.replace(/^\+/, "");
    if (/^0\d{10}$/.test(v)) v = v.slice(1);
    if (/^[6-9]\d{9}$/.test(v)) v = "91" + v;
    if (/^91[6-9]\d{9}$/.test(v)) return { ok: true, normalized: v };
    return { ok: false, error: "Enter a 10-digit Indian mobile number, like 98765 43210." };
  }

  function checkFRN(value) {
    const v = clean(value);
    if (/^\d{6}[A-Z]$/.test(v) || /^[A-Z]\d{6}$/.test(v)) return { ok: true };
    return { ok: false, error: "The firm registration number is usually 6 digits and a letter, like 012345S." };
  }

  // ---- money -----------------------------------------------------------

  function inWords(n) {
    n = Number(n) || 0;
    if (n >= 1e7) return `Rs ${trim2(n / 1e7)} crore`;
    if (n >= 1e5) return `Rs ${trim2(n / 1e5)} lakh`;
    return `Rs ${indianGrouping(n)}`;
  }
  const trim2 = (x) => String(Math.round(x * 100) / 100);
  function indianGrouping(n) {
    const s = String(Math.round(n));
    if (s.length <= 3) return s;
    const last3 = s.slice(-3);
    return s.slice(0, -3).replace(/\B(?=(\d{2})+(?!\d))/g, ",") + "," + last3;
  }

  // ---- TOML ------------------------------------------------------------

  const DATE_KEYS = new Set([
    "incorporation_date", "registration_date", "appointed_on", "dsc_valid_until", "tracking_since",
  ]);
  const DATE_TABLES = new Set(["agm_dates"]);

  function tomlKey(k) { return /^[A-Za-z_][A-Za-z0-9_-]*$/.test(k) ? k : JSON.stringify(k); }
  function tomlValue(v, isDate) {
    if (isDate && parseISO(v)) return String(v);
    if (typeof v === "boolean") return v ? "true" : "false";
    if (typeof v === "number") return Number.isInteger(v) ? String(v) : String(v);
    if (Array.isArray(v)) return "[" + v.map((x) => tomlValue(x, false)).join(", ") + "]";
    if (v && typeof v === "object")
      return "{ " + Object.entries(v).filter(([, x]) => x !== null && x !== undefined)
        .map(([k, x]) => `${tomlKey(k)} = ${tomlValue(x, DATE_KEYS.has(k))}`).join(", ") + " }";
    return JSON.stringify(String(v));
  }
  const isTable = (v) => v && typeof v === "object" && !Array.isArray(v);
  const isTableArray = (v) => Array.isArray(v) && v.length > 0 && v.every(isTable);

  /** Serialise a plain object to TOML: scalars first, then [tables], then [[arrays of tables]]. */
  function toToml(obj, header) {
    const lines = header ? header.split("\n").map((l) => "# " + l) : [];
    const entries = Object.entries(obj).filter(([, v]) => v !== null && v !== undefined && !(Array.isArray(v) && v.length === 0));
    const scalarLine = (k, v, parentKey) => `${tomlKey(k)} = ${tomlValue(v, DATE_KEYS.has(k) || DATE_TABLES.has(parentKey))}`;
    for (const [k, v] of entries) if (!isTable(v) && !isTableArray(v)) lines.push(scalarLine(k, v));
    for (const [k, v] of entries) {
      if (!isTable(v)) continue;
      const inner = Object.entries(v).filter(([, x]) => x !== null && x !== undefined);
      if (!inner.length) continue;
      lines.push("", `[${tomlKey(k)}]`);
      for (const [ik, iv] of inner) lines.push(scalarLine(ik, iv, k));
    }
    for (const [k, v] of entries) {
      if (!isTableArray(v)) continue;
      for (const item of v) {
        lines.push("", `[[${tomlKey(k)}]]`);
        for (const [ik, iv] of Object.entries(item)) if (iv !== null && iv !== undefined) lines.push(scalarLine(ik, iv, k));
      }
    }
    return lines.join("\n").replace(/^\n+/, "") + "\n";
  }

  const api = {
    D, parseISO, iso, addMonths, fyContaining, fyFirstFor, lastClosedFy, deadlines, warnings,
    isSmallCompany: (p) => isSmallCompany(norm(p)), stateCategory: (p) => stateCategory(norm(p)),
    checkCIN, checkLLPIN, checkGSTIN, gstinCheckChar, checkPAN, checkDIN, checkEmail, checkMobile, checkFRN,
    GST_STATE_CODES, STATES, inWords, indianGrouping, toToml,
  };
  root.SmallcoEngine = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})(typeof globalThis !== "undefined" ? globalThis : this);
