"""Hook handlers and plain-text reports. Python standard library only."""
from __future__ import annotations

from contextlib import closing
import argparse
import json
import sys
from collections import defaultdict
from datetime import datetime, timezone, timedelta
from decimal import Decimal
import sqlite3

from . import allocations as alloc, config, paths, rates
from .db import connect, utc_now

USAGE_KEYS = {
    "input": ("input_tokens", "inputTokens", "prompt_tokens", "promptTokens"),
    "cached": ("cached_input_tokens", "cachedInputTokens", "cache_read_input_tokens", "cacheReadInputTokens"),
    "output": ("output_tokens", "outputTokens", "completion_tokens", "completionTokens"),
    "cache_write": ("cache_write_input_tokens", "cacheWriteInputTokens"),
    "reasoning": ("reasoning_output_tokens", "reasoningOutputTokens"),
}


def get_num(data: dict, keys: tuple[str, ...]) -> int | None:
    for key in keys:
        val = data.get(key)
        if isinstance(val, int) and not isinstance(val, bool) and val >= 0:
            return val
    return None


def extract_usage(raw: object) -> dict[str, int | None]:
    if not isinstance(raw, dict):
        return {k: None for k in USAGE_KEYS}
    result = {k: get_num(raw, keys) for k, keys in USAGE_KEYS.items()}
    # Note: input_tokens already includes cached_input_tokens. Do not add twice.
    return result


def handle_model_request(payload: dict) -> None:
    level, source = rates.effort(payload)
    usage = extract_usage(payload.get("token_usage"))
    # Store rows without counters to show data gaps rather than hiding them.
    with closing(connect()) as conn, conn:
        conn.execute("""INSERT INTO requests
            (at, session_id, turn_id, model, status, input_tokens, cached_input_tokens,
             output_tokens, cache_write_input_tokens, reasoning_output_tokens, cwd, effort, effort_source)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (utc_now(), str(payload.get("session_id") or "unknown"),
             str(payload.get("turn_id") or "unknown"),
             str(payload.get("model") or "unknown"),
             str(payload.get("status") or "unknown"),
             usage["input"], usage["cached"], usage["output"],
             usage["cache_write"], usage["reasoning"],
             str(payload.get("cwd") or ""), level, source))


def sum_rows(rows: list[tuple], book) -> tuple[list[dict], int, int]:
    grouped = defaultdict(lambda: {"attempts": 0, "missing": 0, "input": 0, "cached": 0,
                                  "output": 0, "reasoning": 0, "known": Decimal(0),
                                  "unpriced": 0, "issues": set(), "missing_fields": set()})
    for model, status, inp, cached, output, writes, reasoning, at, level, source, *tier in rows:
        rec = grouped[model, level or "?", source or "?"]
        rec["attempts"] += 1
        if None in (inp, cached, output):
            rec["missing"] += 1
        for key, value in (("input", inp), ("cached", cached), ("output", output)):
            if value is None:
                rec["missing_fields"].add(key)
            rec[key] += value or 0
        rec["reasoning"] += reasoning or 0
        amount, issue = rates.quote(book.lookup(model, at, tier[1] if len(tier)>1 else None), inp, cached, output, writes, *tier[:1])
        if issue:
            rec["unpriced"] += 1
            rec["issues"].add(issue)
        else:
            rec["known"] += amount
    results = []
    for (model, level, source), rec in sorted(grouped.items()):
        rec["model"] = f"{model} [{level}" + (" / ustawienie wątku" if source == "thread" else "") + "]"
        rec["price"] = rec["known"] if rec["attempts"] > rec["unpriced"] else None
        rec["pricing_issue"] = (f"Bez wyceny {rec['unpriced']}/{rec['attempts']}: " +
                                ", ".join(sorted(rec["issues"]))) if rec["issues"] else None
        results.append(rec)
    return results, len(rows), sum(r["missing"] for r in results)


def render(rows: list[tuple], heading: str, book) -> str:
    recs, attempts, missing = sum_rows(rows, book)
    if not recs:
        return f"{heading}\nBrak danych z PostModelRequest. Sprawdź Settings > Hooks w Codex albo uruchom: aitrack doctor."
    total_in = sum(x["input"] for x in recs)
    total_cache = sum(x["cached"] for x in recs)
    total_out = sum(x["output"] for x in recs)
    total_reasoning = sum(x["reasoning"] for x in recs)
    money = sum((Decimal(x["price"]) for x in recs if x["price"] is not None), Decimal(0))
    priced_all = all(not x["unpriced"] for x in recs)
    suffix = " [tylko znane wartości; część liczników niedostępna]" if missing else ""
    lines = [heading + suffix,
             f"Input: {total_in:,} (w tym cache: {total_cache:,})",
             f"Output: {total_out:,}" + (f" (w tym reasoning: {total_reasoning:,})" if total_reasoning else ""),
             f"Łącznie I+O: {total_in+total_out:,} tokenów",
             f"Wywołania modelu: {attempts} (braki danych: {missing})",
             "Modele:"]
    for r in recs:
        price_str = rates.money(r["price"]) if r["price"] is not None else "koszt nieznany"
        i = "?" if "input" in r["missing_fields"] else f"{r['input']:,}"
        c = "?" if "cached" in r["missing_fields"] else f"{r['cached']:,}"
        o = "?" if "output" in r["missing_fields"] else f"{r['output']:,}"
        lines.append(f"  • {r['model']}: I={i}; cache={c}; O={o}; {price_str}")
        if r["pricing_issue"]:
            lines.append(f"    ⚠ {r['pricing_issue']}")
    if priced_all:
        lines.append(f"Ekwiwalent API Standard: {rates.money(money)}")
    elif any(r["price"] is not None for r in recs):
        lines.append(f"Znany częściowy ekwiwalent API: {rates.money(money)} (niepełna wycena)")
    else:
        lines.append("Brak wyceny API dla tego okresu.")
    lines.append("Szacunek API Standard bez narzędzi i VAT. Opłaty abonamentowe Codex są rozliczane osobno.")
    return "\n".join(lines)


def rows_for_turn(conn: sqlite3.Connection, session_id: str, turn_id: str) -> list[tuple]:
    return conn.execute("""SELECT model, status, input_tokens, cached_input_tokens,
        output_tokens, cache_write_input_tokens, reasoning_output_tokens,at,effort,effort_source FROM requests
        WHERE session_id=? AND turn_id=?""", (session_id, turn_id)).fetchall()


def handle_stop(payload: dict) -> dict:
    # Stop continuation runs its own model call and has its own usage. We avoid recursion.
    if payload.get("stop_hook_active") is True:
        return {}
    session, turn = (str(payload.get(x) or "unknown") for x in ("session_id", "turn_id"))
    with closing(connect()) as conn, conn:
        # The write is synchronous, so PostModelRequest data should already be stored.
        rows = rows_for_turn(conn, session, turn)
        text = render(rows, "Zużycie tokenów — ostatnie zadanie", rates.Book(conn))
        conn.execute("INSERT OR REPLACE INTO reports(session_id,turn_id,at,report) VALUES(?,?,?,?)",
                     (session, turn, utc_now(), text))
    (paths.data_dir() / "last-report.txt").write_text(text + "\n", encoding="utf-8")
    if not config.load()["auto_append"] or not rows:
        return {}
    if not any(x[2] is not None for x in rows):
        return {}
    # A continuation costs additional tokens. It may appear as a separate assistant message.
    reason = ("To zakończone zadanie ma lokalny raport zużycia tokenów. "
              "Wyświetl użytkownikowi TYLKO poniższy blok jako krótkie uzupełnienie poprzedniej odpowiedzi; "
              "nie wykonuj żadnych narzędzi ani zmian w plikach.\n\n" + text)
    return {"decision": "block", "reason": reason}


def run_hook() -> None:
    try:
        payload = json.load(sys.stdin)
        name = payload.get("hook_event_name")
        if name == "PostToolUse":
            with closing(connect()) as conn, conn:
                alloc.auto(conn,payload)
            return
        if name == "PostModelRequest":
            handle_model_request(payload)
            return  # diagnostic event: no output
        if name == "Stop":
            print(json.dumps(handle_stop(payload), ensure_ascii=False))
            return
    except Exception as exc:
        # Never interrupt coding tasks because telemetry failed.
        print(f"Codex token tracker: {exc}", file=sys.stderr)
        return


def run_report(args: argparse.Namespace) -> None:
    with closing(connect()) as conn, conn:
        if args.last:
            r = conn.execute("SELECT report FROM reports ORDER BY at DESC LIMIT 1").fetchone()
            print(r[0] if r else "Brak zakończonych zadań w bazie.")
            return
        if args.session:
            rows = conn.execute("""SELECT model,status,input_tokens,cached_input_tokens,
                output_tokens,cache_write_input_tokens,reasoning_output_tokens,at,effort,effort_source,cache_1h,rowid FROM requests
                WHERE session_id=?""", (args.session,)).fetchall()
            print(render(rows, f"Zużycie sesji {args.session}", rates.Book(conn)))
            return
        since = (datetime.now(timezone.utc)-timedelta(days=args.days)).isoformat()
        rows = conn.execute("""SELECT model,status,input_tokens,cached_input_tokens,
            output_tokens,cache_write_input_tokens,reasoning_output_tokens,at,effort,effort_source,cache_1h,rowid FROM requests
            WHERE at>=?""", (since,)).fetchall()
        print(render(rows, f"Zużycie z ostatnich {args.days} dni", rates.Book(conn)))
