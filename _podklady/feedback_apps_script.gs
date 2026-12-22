/** @OnlyCurrentDoc */
// Archiradar - zpětná vazba. Vložit do Google Sheetu "Archiradar – zpětná vazba"
// (Rozšíření → Apps Script), nasadit jako webovou aplikaci: spouštět jako já, přístup kdokoli.
const NOTIFY = Session.getEffectiveUser().getEmail();

function doPost(e) {
  let d = {};
  try { d = JSON.parse(e.postData.contents || "{}"); } catch (err) { return out("bad json"); }
  const text = String(d.text || "").trim().slice(0, 5000);
  if (text.length < 3) return out("empty");
  const contact = String(d.contact || "").trim().slice(0, 200);
  const page = String(d.page || "").slice(0, 200);
  const sheet = SpreadsheetApp.getActiveSpreadsheet().getSheets()[0];
  if (sheet.getLastRow() === 0) sheet.appendRow(["čas", "námět", "kontakt", "stránka"]);
  // leading ' stops a text starting with = + - @ from running as a formula
  const safe = s => /^[=+\-@]/.test(s) ? "'" + s : s;
  sheet.appendRow([new Date(), safe(text), safe(contact), page]);
  MailApp.sendEmail(NOTIFY, "Archiradar – nový námět",
    text + "\n\n" + (contact ? "Kontakt: " + contact + "\n" : "") + "Tabulka: " + SpreadsheetApp.getActiveSpreadsheet().getUrl());
  return out("ok");
}

function out(s) { return ContentService.createTextOutput(s); }
