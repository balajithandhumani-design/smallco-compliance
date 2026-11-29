/**
 * Receives onboarding form submissions and keeps them private to you.
 *
 * For each submission it:
 *   1. adds a row to the "Submissions" sheet of the spreadsheet this script is attached to,
 *   2. saves submission.json, profile.toml and records.toml in a private Drive folder,
 *   3. emails you a summary with links to those files.
 *
 * Setup: see web/onboarding/README.md. Deploy as a web app that executes as you, with access
 * for "Anyone". Anyone with the URL can send a submission, but nobody but you can read them.
 */

const FOLDER_NAME = "Client onboarding submissions";
const SHEET_NAME = "Submissions";
const MAX_BYTES = 200000;
const NOTIFY_EMAIL = ""; // leave empty to email the account that owns this script

function doPost(e) {
  try {
    const raw = e && e.postData ? e.postData.contents : "";
    if (!raw || raw.length > MAX_BYTES) return reply({ ok: false, error: "empty or too large" });
    const body = JSON.parse(raw);
    const sub = body.submission;
    if (!sub || sub.schema !== "smallco-onboarding/1" || !sub.profile || !sub.profile.name) {
      return reply({ ok: false, error: "not an onboarding submission" });
    }
    const ref = String(sub.ref || "").replace(/[^A-Z0-9-]/gi, "").slice(0, 20) || "SC-UNKNOWN";
    const lock = LockService.getScriptLock();
    lock.waitLock(20000);
    try {
      const folder = clientFolder(sub.profile.name, ref);
      const files = [
        folder.createFile("submission.json", JSON.stringify(sub, null, 2), "application/json"),
        folder.createFile("profile.toml", String(body.profile_toml || ""), "text/plain"),
        folder.createFile("records.toml", String(body.records_toml || ""), "text/plain"),
      ];
      const r = sub.records || {};
      const c = r.contacts || {};
      sheet().appendRow([
        new Date(), ref, sub.profile.name, sub.profile.entity_type, r.cin || r.llpin || "",
        (sub.profile.gst && sub.profile.gst.gstin) || "", c.name || "", c.email || "", c.whatsapp || "",
        folder.getUrl(), JSON.stringify(sub),
      ]);
      notify(sub, ref, folder, files);
    } finally {
      lock.releaseLock();
    }
    return reply({ ok: true, ref: ref });
  } catch (err) {
    console.error(err);
    return reply({ ok: false, error: "could not save the submission" });
  }
}

function doGet() {
  return reply({ ok: true, service: "smallco-onboarding" });
}

function reply(obj) {
  return ContentService.createTextOutput(JSON.stringify(obj)).setMimeType(ContentService.MimeType.JSON);
}

function sheet() {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  let sh = ss.getSheetByName(SHEET_NAME);
  if (!sh) {
    sh = ss.insertSheet(SHEET_NAME);
    sh.appendRow(["Received", "Ref", "Company", "Type", "CIN / LLPIN", "GSTIN", "Contact", "Email", "WhatsApp", "Files", "Submission JSON"]);
    sh.setFrozenRows(1);
  }
  return sh;
}

function clientFolder(name, ref) {
  const it = DriveApp.getFoldersByName(FOLDER_NAME);
  const root = it.hasNext() ? it.next() : DriveApp.createFolder(FOLDER_NAME);
  const safe = String(name).replace(/[\\/:*?"<>|]+/g, " ").slice(0, 80);
  return root.createFolder(`${safe} (${ref})`);
}

function notify(sub, ref, folder, files) {
  const to = NOTIFY_EMAIL || Session.getEffectiveUser().getEmail();
  const p = sub.profile;
  const c = (sub.records && sub.records.contacts) || {};
  const lines = [
    `New onboarding submission ${ref}`,
    "",
    `Company: ${p.name} (${p.entity_type})`,
    `Contact: ${c.name || "-"}, ${c.email || "-"}${c.whatsapp ? ", +" + c.whatsapp : ""}`,
    `GST: ${p.gst && p.gst.registered ? p.gst.gstin + " (" + p.gst.scheme + ")" : "not registered"}`,
    "",
    `Files: ${folder.getUrl()}`,
    "",
    "To load it into smallco-compliance, download submission.json and run:",
    "  smallco-compliance intake submission.json",
  ];
  MailApp.sendEmail({ to: to, subject: `Onboarding: ${p.name} (${ref})`, body: lines.join("\n") });
}

/** Run this once from the editor to grant permissions and create the sheet. */
function setup() {
  sheet();
  const it = DriveApp.getFoldersByName(FOLDER_NAME);
  if (!it.hasNext()) DriveApp.createFolder(FOLDER_NAME);
}
