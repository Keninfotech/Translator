import argparse
import sqlite3
from pathlib import Path


DB_PATH = Path(__file__).resolve().parent / "data" / "clinic_sessions.db"


def clear_translations(conn: sqlite3.Connection, patient_id: int | None) -> int:
    if patient_id is None:
        cursor = conn.execute("DELETE FROM translations")
        conn.execute("UPDATE patients SET consultation_summary = ''")
        return cursor.rowcount

    cursor = conn.execute("DELETE FROM translations WHERE patient_id = ?", (patient_id,))
    conn.execute(
        "UPDATE patients SET consultation_summary = '' WHERE id = ?",
        (patient_id,),
    )
    return cursor.rowcount


def clear_patients(conn: sqlite3.Connection, patient_id: int | None) -> int:
    if patient_id is None:
        cursor = conn.execute("DELETE FROM patients")
        return cursor.rowcount

    cursor = conn.execute("DELETE FROM patients WHERE id = ?", (patient_id,))
    return cursor.rowcount


def main() -> None:
    parser = argparse.ArgumentParser(description="Clear patient and translation history from clinic_sessions.db")
    parser.add_argument(
        "target",
        choices=["translations", "patient", "all"],
        help="What to delete: only translations, one/all patients, or the full patient dataset.",
    )
    parser.add_argument(
        "--patient-id",
        type=int,
        help="Limit the action to a single patient ID.",
    )
    args = parser.parse_args()

    if not DB_PATH.exists():
        raise SystemExit(f"Database not found: {DB_PATH}")

    with sqlite3.connect(DB_PATH) as conn:
        conn.execute("PRAGMA foreign_keys = ON")

        if args.target == "translations":
            deleted = clear_translations(conn, args.patient_id)
            scope = f"patient {args.patient_id}" if args.patient_id is not None else "all patients"
            print(f"Deleted {deleted} translation record(s) for {scope}.")
        elif args.target == "patient":
            deleted = clear_patients(conn, args.patient_id)
            scope = f"patient {args.patient_id}" if args.patient_id is not None else "all patients"
            print(f"Deleted {deleted} patient record(s) for {scope}.")
        else:
            deleted_translations = clear_translations(conn, args.patient_id)
            deleted_patients = clear_patients(conn, args.patient_id)
            scope = f"patient {args.patient_id}" if args.patient_id is not None else "all patients"
            print(
                f"Deleted {deleted_translations} translation record(s) and "
                f"{deleted_patients} patient record(s) for {scope}."
            )


if __name__ == "__main__":
    main()
