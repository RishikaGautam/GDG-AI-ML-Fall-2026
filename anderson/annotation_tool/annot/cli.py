"""Admin CLI (same operations as the admin page, no server needed).

    python -m annot.cli add-person "Anderson" --admin     # prints a sign-in code (shown once)
    python -m annot.cli reset-code A03
    python -m annot.cli add-annotators A01 A02 A03        # local dev without sign-in
    python -m annot.cli import data/clips.csv [--dry-run]
    python -m annot.cli import-rounds data/rounds.csv
    python -m annot.cli assign [--raters 2] [--seed 0]
    python -m annot.cli export out/
Uses ANNOT_DB / ANNOT_DATA_DIR like the server.
"""
import argparse
import json
from pathlib import Path

from . import aggregate
from .assign import add_rater, assign_all
from .config import settings_from_env
from .db import connect, init_db, utcnow
from .importer import import_manifest


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("add-person"); p.add_argument("name"); p.add_argument("--admin", action="store_true")
    p = sub.add_parser("reset-code"); p.add_argument("annotator_id")
    p = sub.add_parser("add-annotators"); p.add_argument("ids", nargs="+")
    p = sub.add_parser("import"); p.add_argument("csv"); p.add_argument("--dry-run", action="store_true")
    p = sub.add_parser("import-rounds"); p.add_argument("csv")
    p = sub.add_parser("assign"); p.add_argument("--raters", type=int); p.add_argument("--seed", type=int, default=0)
    p = sub.add_parser("add-rater"); p.add_argument("clip_id")
    p = sub.add_parser("export"); p.add_argument("out_dir")
    p = sub.add_parser("backup"); p.add_argument("--dir", default=None)
    args = ap.parse_args()

    s = settings_from_env()
    init_db(s.db_path)
    conn = connect(s.db_path)
    try:
        if args.cmd == "add-person":
            from .auth import add_person
            aid, code = add_person(conn, args.name, "admin" if args.admin else "rater")
            print(f"{args.name} ({aid}) code: {code}\n"
                  f"sign-in link: https://<your-site>/#/login?code={code}\n(shown only once)")
        elif args.cmd == "reset-code":
            from .auth import reset_code
            print(f"new code for {args.annotator_id}: {reset_code(conn, args.annotator_id)}")
        elif args.cmd == "add-annotators":
            with conn:
                conn.executemany("INSERT INTO annotators (annotator_id, active, created_at) "
                                 "VALUES (?, 1, ?) ON CONFLICT(annotator_id) DO UPDATE SET active = 1",
                                 [(a, utcnow()) for a in args.ids])
            print("annotators:", [r[0] for r in conn.execute("SELECT annotator_id FROM annotators")])
        elif args.cmd == "import":
            rep = import_manifest(conn, Path(args.csv).read_text(encoding="utf-8-sig"),
                                  s.data_dir, args.dry_run)
            for e in rep.header_errors:
                print("HEADER ERROR:", e)
            for r in rep.rows:
                if r.errors or r.warnings:
                    print(f"row {r.row} {r.clip_id} [{r.outcome}]",
                          "; ".join(r.errors + [f"warn: {w}" for w in r.warnings]))
            print(json.dumps(rep.counts), "(dry run)" if args.dry_run else "")
        elif args.cmd == "import-rounds":
            from .rounds import import_rounds
            rep = import_rounds(conn, Path(args.csv).read_text(encoding="utf-8-sig"), s.data_dir)
            for e in rep["header_errors"]:
                print("HEADER ERROR:", e)
            for r in rep["rows"]:
                print(f"row {r['row']} {r['round_id']} [{r['outcome']}]", "; ".join(r["errors"]))
        elif args.cmd == "assign":
            print(json.dumps(assign_all(conn, args.raters or s.raters_per_clip, args.seed), indent=2))
        elif args.cmd == "add-rater":
            print("assigned", add_rater(conn, args.clip_id))
        elif args.cmd == "backup":
            import sqlite3
            from datetime import datetime
            out = Path(args.dir or s.db_path.parent / "backups"); out.mkdir(parents=True, exist_ok=True)
            dest = out / f"annotations-{datetime.now():%Y%m%d-%H%M}.db"
            with sqlite3.connect(dest) as b:
                conn.backup(b)  # consistent copy even while the server is writing
            print("backed up to", dest)
        elif args.cmd == "export":
            out = Path(args.out_dir); out.mkdir(parents=True, exist_ok=True)
            (out / "annotations.csv").write_text(aggregate.to_csv(
                aggregate.annotation_rows(conn), aggregate.ANNOTATION_HEADERS))
            (out / "labels.csv").write_text(aggregate.to_csv(
                [r for r, _ in aggregate.label_rows(conn)], aggregate.LABEL_HEADERS))
            (out / "assignment_status.csv").write_text(aggregate.to_csv(
                aggregate.assignment_rows(conn), aggregate.ASSIGNMENT_HEADERS))
            print("wrote", out)
    finally:
        conn.close()


if __name__ == "__main__":
    main()
