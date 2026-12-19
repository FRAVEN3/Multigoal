/* Scheda "⭐ Selezione": la selezione del giorno preparata dall'aggiornamento (build_selection in engine/slips.py),
   sulle partite dei prossimi 2 giorni e solo nei campionati affidabili per quella giocata:
   singola, doppia, i 3 marcatori più probabili, multipla Multigol a quota ~3, Batistuta su 3 partite. */
(function () {
  "use strict";
  const MG = window.MG;
  if (!MG || !MG.D || !MG.slipHtml) return;
  const { D, esc, pct, q2 } = MG;
  const R = D.selezione || {};
  const B = Object.fromEntries(D.bollette.map((b) => [b.id, b]));
  const slip = (id) => B[id] || null;

  // probabilità che segnino almeno k dei 3 marcatori
  function atLeast(ps) {
    const dp = [1].concat(ps.map(() => 0));
    ps.forEach((p) => { for (let j = ps.length; j > 0; j--) dp[j] = dp[j] * (1 - p) + dp[j - 1] * p; dp[0] *= 1 - p; });
    return ps.map((_, i) => dp.slice(i + 1).reduce((a, b) => a + b, 0));
  }

  function block(n, title, why, s) {
    if (!s) return `<h2>${n}. ${title}</h2><div class="empty">Oggi non ci sono partite adatte.</div>`;
    return `<h2>${n}. ${title}</h2><div class="small muted" style="margin:-4px 4px 6px">${why}</div>${MG.slipHtml(s, false)}`;
  }

  function view() {
    if (!Object.keys(R).length) return `<div class="empty">La selezione arriva con l'aggiornamento, quando ci sono partite nei prossimi 2 giorni.</div>`;
    const single = slip(R.singola), dbl = slip(R.doppia), mg3 = slip(R.mg3), bat = slip(R.bat);
    const sc = (R.marcatori || []).map(slip).filter(Boolean);
    const ps = sc.map((s) => s.picks[0].p), al = atLeast(ps);
    const q = (s) => s && s.picks.reduce((a, p) => a * p.min_odds, 1);
    return `<div class="note"><b>La selezione del giorno</b>: le giocate che l'app ritiene migliori nelle partite dei prossimi 2 giorni, solo nei campionati affidabili per quel tipo di giocata.
      Ogni bolletta ha le caselle per le tue quote, il risultato in diretta e "L'ho giocata"; si controllano da sole come le altre.
      Le partite di singola, doppia e multipla Multigol sono tutte diverse: puoi giocarle insieme senza che un solo risultato le faccia perdere tutte.</div>
      ${block(1, "Singola", `La giocata più probabile che paga almeno 1,25 · probabilità <b>${single ? pct(single.prob) : "–"}</b>`, single)}
      ${block(2, "Doppia", `Le due giocate più probabili dopo la singola · insieme <b>${dbl ? pct(dbl.prob) : "–"}</b>, quota minima ${dbl ? q2(q(dbl)) : "–"}`, dbl)}
      <h2>3. Tre marcatori</h2>
      <div class="small muted" style="margin:-4px 4px 6px">I tre giocatori con la probabilità più alta di segnare, in partite diverse, dal più probabile.
        ${sc.length === 3 ? `Almeno uno dei tre: <b>${pct(al[0])}</b> · almeno due: <b>${pct(al[1])}</b> · tutti e tre: <b>${pct(al[2])}</b>.` : ""}
        Da 100 minuti prima della partita l'app controlla le formazioni ufficiali.</div>
      ${sc.length ? `<div class="card">${sc.map((s, i) => { const p = s.picks[0]; return `<div class="optrow"><span><b>${i + 1}.</b> ${esc(p.name.replace(/^Segna /, ""))} <span class="small muted">${esc(p.home)} – ${esc(p.away)}</span></span><b>${pct((D.partite.find((f) => f.id === p.fx) || { est: { probs: {} } }).est.probs[p.markets[0]] || p.p)}</b></div>`; }).join("")}
        ${sc.length >= 2 ? `<div class="row" style="margin:8px 0 0"><button class="btn" data-selsys="${sc.length}">Gioca tutti e ${sc.length} (multipla)</button><button class="btn" style="background:#0e7490" data-selsys="2">Sistema 2 su ${sc.length}</button><button class="btn" style="background:#0e7490" data-selsys="1">Singole (1 su ${sc.length})</button></div>` : ""}</div>
        ${sc.map((s) => MG.slipHtml(s, false)).join("")}` : `<div class="empty">Oggi non ci sono marcatori disponibili.</div>`}
      ${block(4, "Multigol a quota 3", `Le fasce Multigol più sicure, in partite diverse da singola e doppia, con la quota più vicina a 3 · probabilità <b>${mg3 ? pct(mg3.prob) : "–"}</b>, quota equa ${mg3 ? q2(mg3.fair) : "–"} (conviene giocarla da ${mg3 ? q2(q(mg3)) : "–"} in su)`, mg3)}
      ${block(5, "Batistuta 3 partite", `Le 3 partite con più "GG in almeno un tempo": per ognuna giochi GG-GG, GG-NG e NG-GG (27 colonne). Si vince se in tutte e tre c'è GG in almeno un tempo · probabilità <b>${bat ? pct(bat.prob) : "–"}</b>`, bat)}
      <div class="small muted" style="margin:10px 4px">Sono stime statistiche, non certezze: gioca solo se la quota del tuo bookmaker è almeno la "quota min".</div>`;
  }

  MG.views.selezione = view;
  // i tre marcatori come multipla o sistema nel costruttore della scheda Sistema
  document.getElementById("main").addEventListener("click", (ev) => {
    const t = ev.target.closest("[data-selsys]");
    if (!t || MG.state.tab !== "selezione" || !MG.sis) return;
    const FX = MG.sis.FX;
    const its = (R.marcatori || []).map(slip).filter(Boolean).map((s) => { const p = s.picks[0]; return { fx: FX[p.fx], opts: [{ mk: p.markets[0], odds: MG.sis.defOdds(FX[p.fx], p.markets[0]) }] }; }).filter((it) => it.fx);
    if (its.length) MG.sis.openInBuilder(its, [Math.min(+t.dataset.selsys, its.length)], 10);
  });
})();
