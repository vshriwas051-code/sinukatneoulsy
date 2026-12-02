"""Read-only SQL shell for MediTrack.

    python db_shell.py                         interactive shell
    python db_shell.py "SELECT * FROM beds"    run one query and exit

The same run_query() function powers the in-app SQL console (page 9).
Shortcuts: .tables  .views  .triggers  .indexes  .schema <name>  .help  .quit
"""
import re
import sqlite3
import sys
import time

from db import DB_PATH, get_readonly_db

MAX_ROWS = 500
TIME_LIMIT_S = 3.0
HELP = (".tables          tables with row counts\n"
        ".views           views\n"
        ".triggers        triggers (timing, event, table)\n"
        ".indexes         indexes\n"
        ".schema <name>   CREATE statement of a table/view/trigger/index (all if no name)\n"
        ".help            this help")


def _authorizer(action, arg1, arg2, _db, _src):
    """Extra guard on top of mode=ro + query_only: no ATTACH and no switching the guards off."""
    if action in (sqlite3.SQLITE_ATTACH, sqlite3.SQLITE_DETACH):
        return sqlite3.SQLITE_DENY
    if (action == sqlite3.SQLITE_PRAGMA and arg2 is not None
            and (arg1 or "").lower() in ("query_only", "writable_schema")):
        return sqlite3.SQLITE_DENY
    return sqlite3.SQLITE_OK


def open_readonly(db_path=None):
    conn = get_readonly_db(db_path)
    conn.set_authorizer(_authorizer)
    return conn


def _friendly(exc, sql):
    msg = str(exc)
    verb = (sql.split() or ["This"])[0].upper()
    if "readonly" in msg or "read-only" in msg:
        return (f"Read-only console: {verb} is not allowed. The database is opened read-only "
                f"(mode=ro + PRAGMA query_only = ON), so INSERT/UPDATE/DELETE/DROP/CREATE all fail. "
                f"Use the app pages to change data.")
    if "one statement at a time" in msg:
        return "Run one statement at a time (remove everything after the first ';')."
    if "interrupted" in msg:
        return f"The query ran longer than {TIME_LIMIT_S:.0f} seconds and was stopped."
    if "not authorized" in msg:
        return f"Read-only console: {verb} is not allowed here."
    return f"SQL error: {msg}"


def _result(**kw):
    base = {"ok": True, "columns": [], "rows": [], "row_count": 0, "truncated": False,
            "ms": 0.0, "message": "", "schema": None}
    base.update(kw)
    return base


def _error(message):
    return _result(ok=False, message=message)


def _names(conn, kind):
    return [r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type = ? AND name NOT LIKE 'sqlite_%' ORDER BY name",
        (kind,))]


def _dot(conn, text):
    parts = text.split()
    cmd, arg = parts[0].lower(), (parts[1] if len(parts) > 1 else None)
    if cmd == ".help":
        return _result(message=HELP)
    if cmd == ".tables":
        rows = []
        for name in _names(conn, "table"):
            quoted = '"' + name.replace('"', '""') + '"'  # name comes from sqlite_master
            rows.append((name, conn.execute(f"SELECT COUNT(*) FROM {quoted}").fetchone()[0]))
        return _result(columns=["table", "rows"], rows=rows, row_count=len(rows))
    if cmd == ".views":
        rows = [(n,) for n in _names(conn, "view")]
        return _result(columns=["view"], rows=rows, row_count=len(rows))
    if cmd == ".indexes":
        rows = conn.execute("SELECT name, tbl_name FROM sqlite_master WHERE type = 'index' "
                            "AND name NOT LIKE 'sqlite_%' ORDER BY tbl_name, name").fetchall()
        rows = [tuple(r) for r in rows]
        return _result(columns=["index", "table"], rows=rows, row_count=len(rows))
    if cmd == ".triggers":
        rows = []
        for r in conn.execute("SELECT name, tbl_name, sql FROM sqlite_master "
                              "WHERE type = 'trigger' ORDER BY name"):
            m = re.search(r"\b(BEFORE|AFTER|INSTEAD OF)\s+(INSERT|UPDATE|DELETE)", r["sql"], re.I)
            rows.append((r["name"], m.group(1).upper() if m else "", m.group(2).upper() if m else "",
                         r["tbl_name"]))
        return _result(columns=["trigger", "timing", "event", "table"], rows=rows, row_count=len(rows))
    if cmd == ".schema":
        if arg:
            found = conn.execute("SELECT type, name, sql FROM sqlite_master WHERE name = ? "
                                 "AND sql IS NOT NULL", (arg,)).fetchall()
            if not found:
                return _error(f"No table, view, trigger or index named '{arg}'. Try .tables")
        else:
            found = conn.execute("SELECT type, name, sql FROM sqlite_master WHERE sql IS NOT NULL "
                                 "AND name NOT LIKE 'sqlite_%' ORDER BY "
                                 "CASE type WHEN 'table' THEN 1 WHEN 'index' THEN 2 "
                                 "WHEN 'view' THEN 3 ELSE 4 END, name").fetchall()
        return _result(schema=[tuple(r) for r in found], row_count=len(found))
    if cmd in (".quit", ".exit"):
        return _result(message="(.quit only works in the terminal shell)")
    return _error(f"Unknown command {cmd}. Available:\n{HELP}")


def run_query(conn, text):
    """Run one SQL statement or dot command on a read-only connection."""
    text = (text or "").strip()
    if not text:
        return _error("Type a SQL statement or a dot command such as .tables")
    if text.startswith("."):
        return _dot(conn, text)

    sql = re.sub(r";\s*$", "", text)
    start = time.perf_counter()
    conn.set_progress_handler(lambda: int(time.perf_counter() - start > TIME_LIMIT_S), 10000)
    try:
        cur = conn.execute(sql)
        if cur.description is None:
            return _result(message="Statement executed (no rows returned).",
                           ms=(time.perf_counter() - start) * 1000)
        columns = [c[0] for c in cur.description]
        rows = [tuple(r) for r in cur.fetchmany(MAX_ROWS)]
        total = len(rows)
        more = cur.fetchmany(1000)
        while more:
            total += len(more)
            more = cur.fetchmany(1000)
    except (sqlite3.Error, sqlite3.Warning) as e:
        return _error(_friendly(e, sql))
    finally:
        conn.set_progress_handler(None, 0)
    return _result(columns=columns, rows=rows, row_count=total, truncated=total > len(rows),
                   ms=(time.perf_counter() - start) * 1000)


# --------------------------------------------------------------------------
# Terminal output
# --------------------------------------------------------------------------
def _cell(value, width=40):
    text = "NULL" if value is None else str(value).replace("\n", " ")
    return text if len(text) <= width else text[: width - 3] + "..."


def format_result(res):
    if not res["ok"]:
        return "Error: " + res["message"]
    if res["schema"] is not None:
        return "\n\n".join(f"-- {t} {n}\n{s};" for t, n, s in res["schema"])
    if not res["columns"]:
        return res["message"]
    cols = list(res["columns"])
    rows = [[_cell(v) for v in r] for r in res["rows"]]
    widths = [max([len(c)] + [len(r[i]) for r in rows]) for i, c in enumerate(cols)]
    line = "+-" + "-+-".join("-" * w for w in widths) + "-+"
    out = [line, "| " + " | ".join(c.ljust(w) for c, w in zip(cols, widths)) + " |", line]
    for r in rows:
        out.append("| " + " | ".join(v.ljust(w) for v, w in zip(r, widths)) + " |")
    out.append(line)
    footer = f"{res['row_count']} row{'' if res['row_count'] == 1 else 's'}"
    if res["truncated"]:
        footer += f" (showing first {len(rows)})"
    if res["ms"]:
        footer += f" in {res['ms']:.1f} ms"
    out.append(footer)
    return "\n".join(out)


def main(argv):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    if not DB_PATH.exists():
        print(f"{DB_PATH.name} not found. Run: python seed.py")
        return 1
    conn = open_readonly()
    try:
        if len(argv) > 1:  # one-shot mode
            res = run_query(conn, " ".join(argv[1:]))
            print(format_result(res))
            return 0 if res["ok"] else 1

        print(f"MediTrack read-only SQL shell - {DB_PATH}")
        print("End SQL with ';'. Type .help for shortcuts, .quit to exit.\n")
        buffer = ""
        while True:
            try:
                line = input("meditrack> " if not buffer else "      ...> ")
            except (EOFError, KeyboardInterrupt):
                print()
                break
            if not buffer and line.strip().lower() in (".quit", ".exit", "quit", "exit"):
                break
            if not buffer and line.strip().startswith("."):
                print(format_result(run_query(conn, line)), "\n")
                continue
            buffer += line + "\n"
            if sqlite3.complete_statement(buffer):
                print(format_result(run_query(conn, buffer)), "\n")
                buffer = ""
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
