import csv
import filecmp
from collections import Counter

from recon.generate import PLANTED, generate


def read(path):
    with path.open() as f:
        return list(csv.DictReader(f))


def test_same_seed_gives_identical_files(tmp_path):
    generate(tmp_path / "a", seed=7)
    generate(tmp_path / "b", seed=7)
    for name in ("ledger.csv", "settlement.csv", "ground_truth.csv", "true_pairs.csv"):
        assert filecmp.cmp(tmp_path / "a" / name, tmp_path / "b" / name, shallow=False)


def test_planted_issue_counts(tmp_path):
    generate(tmp_path)
    issues = {(r["issue_id"], r["issue_type"]) for r in read(tmp_path / "ground_truth.csv")}
    counts = Counter(t for _, t in issues)
    assert counts == PLANTED


def test_planted_records_never_overlap(tmp_path):
    generate(tmp_path)
    keys = [(r["side"], r["record_id"]) for r in read(tmp_path / "ground_truth.csv")]
    assert len(keys) == len(set(keys))


def test_clean_settlement_lines_balance(tmp_path):
    generate(tmp_path)
    malformed = {
        r["record_id"]
        for r in read(tmp_path / "ground_truth.csv")
        if r["issue_type"] == "malformed"
    }
    for row in read(tmp_path / "settlement.csv"):
        if row["settlement_id"] in malformed:
            continue
        assert int(row["net_cents"]) == int(row["gross_cents"]) - int(row["fee_cents"])


def test_about_thirty_percent_of_ledger_rows_lack_a_reference(tmp_path):
    generate(tmp_path)
    rows = read(tmp_path / "ledger.csv")
    share = sum(1 for r in rows if not r["payment_ref"]) / len(rows)
    assert 0.25 < share < 0.35


def test_stress_profile_keeps_the_ground_truth_shape(tmp_path):
    generate(tmp_path, profile="stress")
    issues = {(r["issue_id"], r["issue_type"]) for r in read(tmp_path / "ground_truth.csv")}
    assert Counter(t for _, t in issues) == PLANTED


def test_stress_profile_has_repeat_customers(tmp_path):
    generate(tmp_path / "std")
    generate(tmp_path / "stress", profile="stress")

    def repeats(folder):
        rows = read(folder / "ledger.csv")
        return Counter((r["card_last4"], r["amount_cents"]) for r in rows).most_common(1)[0][1]

    assert repeats(tmp_path / "std") <= 3
    assert repeats(tmp_path / "stress") > 10
