from helpers import line, reconcile, sale

from recon import export

TS = "2026-11-03T10:00:00+11:00"


def test_report_views_and_export(conn, tmp_path):
    ledger = [
        sale("L1", TS, 1500, ref="ch_1", store="A"),
        sale("L2", TS, 2500, ref="ch_2", store="B"),  # never settles
    ]
    settlement = [line("S1", "ch_1", "2026-11-04", 1500), line("S9", "ch_9", "2026-11-04", 700)]
    reconcile(conn, tmp_path, ledger, settlement)

    tiers = dict(conn.execute("SELECT tier, records FROM v_tier_summary").fetchall())
    assert tiers == {"auto_cleared": 2, "review": 2}

    stores = dict(
        conn.execute("SELECT store_id, review_value_cents FROM v_unreconciled_by_store").fetchall()
    )
    assert stores == {"B": 2500, "processor only": 700}

    data = export.build(conn)
    assert {e["record_id"] for e in data["exceptions"]} == {"L2", "S9"}
    export.write(data, tmp_path / "data.json")
    assert (tmp_path / "data.js").read_text().startswith("window.RECON_DATA = ")
