"""Aggiornamento settimanale: scarica i risultati, ricalcola le statistiche, crea le bollette
e scrive i dati per la pagina web (docs/data.js).

Uso:  python build.py            (oggi)
      python build.py 2026-10-30 (simula un altro giorno)
"""
import hashlib
import json
import os
import sys
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from engine import backtest, calibration, data, exact, reliability, replay, scorers, tracker
from engine.markets import MARKETS
from engine.slips import build_scorer_slips, build_selection, build_slips
from engine.stats import TeamIndex, estimate, league_summary, team_table

ROOT = os.path.dirname(os.path.abspath(__file__))


def main():
    today = date.fromisoformat(sys.argv[1]) if len(sys.argv) > 1 else date.today()
    with open(os.path.join(ROOT, "config.json"), encoding="utf-8") as f:
        cfg = json.load(f)
    leagues = cfg["leagues"]

    current = data.season_code(today)
    seasons = [current]
    for _ in range(cfg["backtest_stagioni"]):
        seasons.append(data.previous_season(seasons[-1]))

    print(f"Stagione {data.season_label(current)} - scarico i risultati...")
    matches = data.load_all(leagues, seasons)
    played = [m for m in matches if m["date"] < today.isoformat() or m["season"] != current]
    print(f"  {len(played)} partite caricate")

    index = TeamIndex(played)
    played_keys = {(m["lg"], m["home"], m["away"], m["season"]) for m in played}

    # --- backtest (ricalcolato solo se cambiano stagioni o impostazioni) -------
    bt_path = os.path.join(ROOT, "data", "backtest.json")
    bt_key = hashlib.md5(("v2-esatto" + json.dumps(cfg, sort_keys=True) + ",".join(seasons[1:])).encode()).hexdigest()
    bt = None
    if os.path.exists(bt_path):
        with open(bt_path, encoding="utf-8") as f:
            cached = json.load(f)
        if cached.get("key") == bt_key:
            bt = cached["data"]
    if bt is None:
        print("Backtest sulle stagioni passate (una tantum)...")
        bt = backtest.run(played, seasons[1:], cfg)
        with open(bt_path, "w", encoding="utf-8") as f:
            json.dump({"key": bt_key, "data": bt}, f)

    curves = calibration.build(bt["calibrazione"])
    if "affidabilita" not in bt:
        print("Affidabilità dei campionati (una tantum)...")
        bt["affidabilita"] = reliability.run(played, seasons[1:], cfg, curves)
        with open(bt_path, "w", encoding="utf-8") as f:
            json.dump({"key": bt_key, "data": bt}, f)
    excl = reliability.excluded(bt["affidabilita"]) if cfg["affidabilita"]["attiva"] else set()   # per la serie "solo affidabili"
    if "bollette" not in bt:
        print("Bollette rifatte sulle stagioni passate (una tantum)...")
        bt["bollette"] = replay.run(played, seasons[1:], cfg, curves)
        with open(bt_path, "w", encoding="utf-8") as f:
            json.dump({"key": bt_key, "data": bt}, f)

    # --- partite in programma -------------------------------------------------
    print("Calendario e stime...")
    fixtures = []
    horizon = (today + timedelta(days=7)).isoformat()
    min_g = cfg["statistiche"]["partite_minime"]
    lg_pool = {lg: exact.league_pool(sorted((m for m in played if m["lg"] == lg), key=lambda m: m["date"]), current)
               for lg in leagues}
    re_names = {}
    for fx in data.load_fixtures(leagues):
        if not (today.isoformat() <= fx["date"] <= horizon):
            continue
        if (fx["lg"], fx["home"], fx["away"], current) in played_keys:
            continue
        fx["id"] = hashlib.md5(f'{fx["lg"]}{fx["date"]}{fx["home"]}{fx["away"]}'.encode()).hexdigest()[:8]
        fx["est"] = estimate(fx["home"], fx["away"], current, index, cfg)
        fx["est"]["raw"] = dict(fx["est"]["probs"])
        fx["est"]["probs"] = {k: calibration.apply(curves, k, v) for k, v in fx["est"]["probs"].items()}
        # partite di riferimento delle due squadre: servono al costruttore di sistemi
        # per calcolare la probabilità di più giocate insieme sulla stessa partita
        sc = lambda ms: [[m["fh"], m["fa"], m["hh"], m["ha"]] for m in ms]
        fx["sample_h"] = sc(index.sample(fx["home"], current, cfg))
        fx["sample_a"] = sc(index.sample(fx["away"], current, cfg))
        # risultati esatti (modello a gol attesi, tarato con il backtest come gli altri mercati)
        rx = exact.estimate(fx["home"], fx["away"], current, index, lg_pool.get(fx["lg"], []), cfg)
        if rx:
            lh, la, cells = rx
            for (h, a), v in cells.items():
                if h <= exact.SHOW_G and a <= exact.SHOW_G:
                    k = exact.code(h, a)
                    re_names[k] = f"Risultato esatto {h}-{a}"
                    fx["est"]["raw"][k] = round(v, 4)
                    fx["est"]["probs"][k] = calibration.apply(curves, "RS", round(v, 4))
            fx["re"] = {"lh": round(lh, 2), "la": round(la, 2),
                        "m": [[round(cells[(h, a)], 4) for a in range(exact.MAX_G + 1)] for h in range(exact.MAX_G + 1)]}
        fx["ok"] = fx["est"]["games_home"] >= min_g and fx["est"]["games_away"] >= min_g
        fixtures.append(fx)
    fixtures.sort(key=lambda f: (f["date"], f["time"], f["lg"]))
    print(f"  {len(fixtures)} partite nei prossimi 7 giorni")

    # tre serie di bollette: con tutti i campionati (come sempre), solo con i campionati affidabili
    # nelle stagioni passate e solo con quelli affidabili nella stagione in corso.
    # "set" dice in quali serie compare ogni bolletta (se è uguale in più serie, compare in tutte).
    rel_cur = reliability.run_current(played, current, cfg, curves)
    excl_cur = reliability.excluded(rel_cur) if cfg["affidabilita"]["attiva"] else set()
    slips, tips = build_slips(fixtures, cfg)
    for s in slips:
        s["set"] = ["tutti"]
    by_id = {s["id"]: s for s in slips}
    for name, ex in (("affidabili", excl), ("stagione", excl_cur)):
        for s in (build_slips(fixtures, cfg, ex)[0] if ex else list(by_id.values())):
            if s["id"] in by_id:
                if name not in by_id[s["id"]]["set"]:
                    by_id[s["id"]]["set"].append(name)
            else:
                s["set"] = [name]
                by_id[s["id"]] = s
                slips.append(s)
    for name, ex in (("stagioni passate", excl), ("stagione in corso", excl_cur)):
        if ex:
            print(f"  poco affidabili ({name}): {', '.join(f'{lg} {t}' for lg, t in sorted(ex))}")
    # --- marcatori (dati ESPN): probabilità di segnare e bollette marcatori ----------
    print("Marcatori (ESPN)...")
    try:
        players, sc_esiti, sc_names = scorers.run(fixtures, played, today, leagues)
    except Exception as e:   # se ESPN non risponde l'aggiornamento continua senza marcatori
        print(f"  ! marcatori non disponibili: {e}")
        players, sc_esiti, sc_names = {}, [], {}
    for fx in fixtures:
        for side in players.get(fx["id"], {}).values():
            for pl in side:
                fx["est"]["probs"][f"SC_{pl['id']}"] = pl["p"]
                fx["est"]["raw"][f"SC_{pl['id']}"] = pl["p"]
    sslips = build_scorer_slips(fixtures, players, cfg)
    for s in sslips:
        s["set"] = ["tutti", "affidabili", "stagione"]
    slips += sslips
    # --- selezione del giorno (scheda "⭐ Selezione"): serie "menu", non compare in Bollette ----------
    sel, sel_roles = build_selection(fixtures, players, cfg, excl, today.isoformat(),
                                     datetime.now(ZoneInfo("Europe/London")).strftime("%H:%M") if sys.argv[1:] == [] else "")
    by_id = {s["id"]: s for s in slips}
    for s in sel:
        if s["id"] in by_id:            # uguale a una bolletta che c'è già: la metto anche nella selezione
            by_id[s["id"]]["set"].append("menu")
        else:
            s["set"] = ["menu"]
            slips.append(s)
    print(f"  selezione del giorno: {', '.join(sel_roles)}")
    print(f"  marcatori: {sum(len(v) for x in players.values() for v in x.values())} giocatori in {len(players)} partite, {len(sslips)} bollette")
    print(f"  {sum('tutti' in s['set'] for s in slips)} bollette create (+{sum('tutti' not in s['set'] for s in slips)} solo nelle serie dei campionati affidabili)")

    # --- storico ---------------------------------------------------------------
    hist = tracker.load()
    added = tracker.add_new(hist, slips, today)
    tracker.settle(hist, played, today, cfg["bollette"]["puntata"], sc_esiti)
    tracker.save(hist)
    print(f"  storico: {added} nuove, {len(hist['slips'])} totali")

    # --- statistiche per campionato ---------------------------------------------
    stats = {}
    for lg in leagues:
        lm = [m for m in played if m["lg"] == lg]
        summ = league_summary(lm, current)
        if summ:
            stats[lg] = {"riepilogo": summ, "squadre": team_table(lm, current)}

    sc_map = {(e["lg"], e["date"], e["home"], e["away"]): e["sc"] for e in sc_esiti}   # chi ha segnato
    out = {
        "aggiornato": datetime.now().strftime("%d/%m/%Y %H:%M"),
        "oggi": today.isoformat(),
        "stagione": data.season_label(current),
        "config": cfg,
        "mercati": {**{m[0]: m[1] for m in MARKETS}, "RS": "Risultato esatto (singolo)", **re_names, **sc_names},
        "marcatori": players,
        "selezione": sel_roles,
        "partite": fixtures,
        "consigli": tips,
        "bollette": slips,
        "storico": hist["slips"][-400:],
        "storico_riepilogo": tracker.summary(hist),
        "statistiche": stats,
        "backtest": bt,
        "affidabilita_stagione": rel_cur,
        "risultati": [
            {**{k: m[k] for k in ("lg", "date", "home", "away", "fh", "fa", "hh", "ha")},
             **({"sc": sc_map[(m["lg"], m["date"], m["home"], m["away"])]} if (m["lg"], m["date"], m["home"], m["away"]) in sc_map else {})}
            for m in played if m["date"] >= (today - timedelta(days=45)).isoformat()
        ],
    }
    os.makedirs(os.path.join(ROOT, "docs"), exist_ok=True)
    with open(os.path.join(ROOT, "docs", "data.js"), "w", encoding="utf-8") as f:
        f.write("window.MG_DATA = ")
        json.dump(out, f, ensure_ascii=False, separators=(",", ":"))
        f.write(";\n")
    stamp_versions()
    print("Fatto: docs/data.js aggiornato.")


def stamp_versions():
    """Aggiunge a ogni file della pagina un numero di versione (?v=...) che cambia quando cambia il file:
    così il telefono scarica subito i file nuovi invece di tenere quelli vecchi in memoria."""
    import re
    docs = os.path.join(ROOT, "docs")
    path = os.path.join(docs, "index.html")
    with open(path, encoding="utf-8") as f:
        html = f.read()

    def ver(m):
        name = m.group(2)
        fp = os.path.join(docs, name)
        if not os.path.exists(fp):
            return m.group(0)
        with open(fp, "rb") as f:
            h = hashlib.md5(f.read()).hexdigest()[:8]
        return f'{m.group(1)}="{name}?v={h}"'

    new = re.sub(r'(src|href)="([\w.-]+\.(?:js|css))(?:\?v=\w+)?"', ver, html)
    # versione dell'intera pagina: l'app la confronta con version.json e, se online ce n'è una più nuova, si ricarica da sola
    page_v = hashlib.md5(re.sub(r'<meta name="mg-ver"[^>]*>', "", new).encode()).hexdigest()[:10]
    meta = f'<meta name="mg-ver" content="{page_v}">'
    new = re.sub(r'<meta name="mg-ver"[^>]*>', meta, new) if 'name="mg-ver"' in new else new.replace("<title>", meta + "\n<title>", 1)
    if new != html:
        with open(path, "w", encoding="utf-8") as f:
            f.write(new)
    with open(os.path.join(docs, "version.json"), "w", encoding="utf-8") as f:
        json.dump({"v": page_v}, f)


if __name__ == "__main__":
    main()
