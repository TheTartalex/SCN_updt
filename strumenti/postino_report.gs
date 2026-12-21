/**
 * SCN · postino dei report (Google Apps Script). Riceve i report dal tasto REPORT di SCN e li spedisce per mail
 * con lo zip (log, sistema, commento) in allegato. La mail di destinazione sta SOLO qui, mai dentro SCN.
 *
 * Come si mette online (una volta sola, ~3 minuti):
 *   1. script.google.com > Nuovo progetto > incolla tutto questo file al posto del codice > scrivi la mail in TO.
 *   2. Esegui una volta la funzione "prova" (in alto) > Autorizza: Google chiede il permesso di mandare mail a tuo nome.
 *   3. Esegui il deployment > Nuovo deployment > tipo "App web" > Esegui come: Me > Chi ha accesso: Chiunque > Esegui.
 *   4. Copia l'URL che finisce con /exec: va in SCN (server.py, REPORT_URL).
 */
const TO = 'LA_TUA_MAIL@esempio.it';   // la mail vera si scrive solo nello script messo online, mai nel repo
const KEY = 'scn-beta-7f3c9a1e52d84b06';     // la stessa di server.py (REPORT_KEY): senza, il postino non spedisce
const MAX_ORA = 40;                           // al massimo tanti report all'ora (protezione da invii a raffica)

function doPost(e) {
  try {
    const d = JSON.parse(e.postData.contents);
    if (d.key !== KEY) return out({ ok: false, error: 'chiave' });
    const cache = CacheService.getScriptCache();
    const n = Number(cache.get('n') || 0);
    if (n >= MAX_ORA) return out({ ok: false, error: 'troppi report in un\'ora: riprova piu\' tardi' });
    cache.put('n', String(n + 1), 3600);

    const commento = String(d.comment || '').slice(0, 8000);
    const titolo = commento.replace(/\s+/g, ' ').slice(0, 70) || 'report senza commento';
    const subject = 'SCN ' + (d.version || '?') + ' · ' + (d.crash ? 'CHIUSURA IMPROVVISA · ' : '') + (d.queued ? '(in coda) ' : '') + titolo;
    const body = [
      'Report da SCN ' + (d.version || '?'),
      'Sistema: ' + (d.os || '?') + ' ' + (d.machine || ''),
      'Quando: ' + (d.when || ''),
      d.crash ? 'SCN si era chiuso all\'improvviso la volta prima.' : '',
      d.contact ? 'Contatto: ' + d.contact : 'Contatto: non lasciato',
      '',
      'Commento:',
      commento || '(nessun commento)',
      '',
      'In allegato: log tecnico, sistema, scanner, impostazioni (niente foto).'
    ].filter(function (x) { return x !== null; }).join('\n');

    const opt = { name: 'SCN report' };
    if (d.zip) opt.attachments = [Utilities.newBlob(Utilities.base64Decode(d.zip), 'application/zip', String(d.name || 'SCN_report.zip'))];
    if (/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(String(d.contact || ''))) opt.replyTo = d.contact;
    MailApp.sendEmail(TO, subject, body, opt);
    return out({ ok: true });
  } catch (err) {
    return out({ ok: false, error: String(err) });
  }
}

function doGet() { return out({ ok: true, scn: 'postino dei report' }); }

function out(o) { return ContentService.createTextOutput(JSON.stringify(o)).setMimeType(ContentService.MimeType.JSON); }

/** prova: manda a te una mail finta, cosi' Google chiede il permesso la prima volta */
function prova() {
  MailApp.sendEmail(TO, 'SCN · prova del postino dei report', 'Se leggi questa mail il postino funziona.');
}
