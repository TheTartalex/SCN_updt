/**
 * SCN · postino dei report (Google Apps Script). Riceve i report dal tasto REPORT di SCN e li spedisce per mail
 * con lo zip (log, sistema, commento) in allegato. La mail di destinazione sta SOLO qui, mai dentro SCN.
 *
 * Come si mette online (una volta sola, ~3 minuti):
 *   1. script.google.com > Nuovo progetto > incolla tutto questo file al posto del codice > scrivi la mail in TO.
 *   2. Scrivi in KEYS la chiave che sta in report.json accanto a SCN (mai nel codice pubblico).
 *   3. Esegui il deployment > Nuovo deployment > tipo "App web" > Esegui come: Me > Chi ha accesso: Chiunque > Esegui.
 *   4. Copia l'URL che finisce con /exec: va in report.json ({"url": ..., "key": ...}).
 *
 * (5.31) Difese contro i report finti: chi ha SCN ha anche la chiave, quindi la chiave da sola non basta. Il postino
 * controlla che il report sia fatto come quelli di SCN (zip vero, piccolo, con sistema.txt dentro, versione nel formato
 * giusto), scarta i doppioni identici e ha un tetto all'ora e al giorno. La chiave vecchia (in chiaro nel codice fino
 * alla 5.30) vale ancora per un po', con un tetto piu' basso.
 */
const TO = 'LA_TUA_MAIL@esempio.it';
const KEYS = { 'CHIAVE_NUOVA': 'ok', 'CHIAVE_VECCHIA': 'old' };
const MAX_ORA = 40, MAX_GIORNO = 150, MAX_GIORNO_OLD = 20;
const MAX_ZIP = 4 * 1024 * 1024;                      // byte dello zip (SCN ne manda al massimo ~3 MB)

function doPost(e) {
  try {
    const d = JSON.parse(e.postData.contents);
    const kind = KEYS[d.key];
    if (!kind) return out({ ok: false, error: 'chiave' });
    if (!/^\d+\.\d+/.test(String(d.version || ''))) return out({ ok: false, error: 'versione' });
    if (!d.zip) return out({ ok: false, error: 'zip mancante' });
    const bytes = Utilities.base64Decode(d.zip);
    if (bytes.length > MAX_ZIP) return out({ ok: false, error: 'zip troppo grande' });
    const blob = Utilities.newBlob(bytes, 'application/zip', 'SCN_report.zip');
    let names = [];
    try { names = Utilities.unzip(blob).map(function (b) { return b.getName(); }); } catch (err) { return out({ ok: false, error: 'zip non valido' }); }
    if (names.indexOf('sistema.txt') < 0) return out({ ok: false, error: 'report non riconosciuto' });

    const cache = CacheService.getScriptCache();
    const dig = Utilities.base64Encode(Utilities.computeDigest(Utilities.DigestAlgorithm.SHA_256, bytes));
    if (cache.get('d:' + dig)) return out({ ok: true, dup: true });       // lo stesso report due volte: una mail sola
    const day = Utilities.formatDate(new Date(), 'UTC', 'yyyyMMdd');
    const n = Number(cache.get('n') || 0), g = Number(cache.get('g' + day) || 0), go = Number(cache.get('o' + day) || 0);
    if (n >= MAX_ORA || g >= MAX_GIORNO || (kind === 'old' && go >= MAX_GIORNO_OLD))
      return out({ ok: false, error: 'troppi report: riprova piu\' tardi' });
    cache.put('n', String(n + 1), 3600); cache.put('g' + day, String(g + 1), 21600); cache.put('d:' + dig, '1', 3600);
    if (kind === 'old') cache.put('o' + day, String(go + 1), 21600);

    const commento = String(d.comment || '').slice(0, 8000);
    const titolo = commento.replace(/\s+/g, ' ').slice(0, 70) || 'report senza commento';
    const subject = 'SCN ' + String(d.version).slice(0, 12) + ' · ' + (d.crash ? 'CHIUSURA IMPROVVISA · ' : '') + (d.queued ? '(in coda) ' : '') + titolo;
    const body = [
      'Report da SCN ' + String(d.version).slice(0, 12) + (kind === 'old' ? ' (chiave vecchia)' : ''),
      'Sistema: ' + String(d.os || '?').slice(0, 200) + ' ' + String(d.machine || '').slice(0, 60),
      'Quando: ' + String(d.when || '').slice(0, 40),
      d.crash ? 'SCN si era chiuso all\'improvviso la volta prima.' : '',
      d.contact ? 'Contatto: ' + String(d.contact).slice(0, 200) : 'Contatto: non lasciato',
      '',
      'Commento:',
      commento || '(nessun commento)',
      '',
      'In allegato: log tecnico, sistema, scanner, impostazioni (niente foto). File: ' + names.join(', ').slice(0, 300)
    ].filter(function (x) { return x !== null; }).join('\n');

    const opt = { name: 'SCN report', attachments: [blob.setName(String(d.name || 'SCN_report.zip').replace(/[^\w.\-]/g, '_').slice(0, 80))] };
    if (/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(String(d.contact || ''))) opt.replyTo = String(d.contact).slice(0, 200);
    MailApp.sendEmail(TO, subject, body, opt);
    return out({ ok: true });
  } catch (err) {
    return out({ ok: false, error: String(err).slice(0, 200) });
  }
}

function doGet() { return out({ ok: true, scn: 'postino dei report' }); }

function out(o) { return ContentService.createTextOutput(JSON.stringify(o)).setMimeType(ContentService.MimeType.JSON); }

/** prova: manda a te una mail finta, cosi' Google chiede il permesso la prima volta */
function prova() {
  MailApp.sendEmail(TO, 'SCN · prova del postino dei report', 'Se leggi questa mail il postino funziona.');
}
