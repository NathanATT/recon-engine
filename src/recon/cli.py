"""Command line interface: `recon --help`."""

from __future__ import annotations

from pathlib import Path

import typer

from recon import db, pipeline
from recon import evaluate as ev
from recon import generate as gen

app = typer.Typer(add_completion=False, no_args_is_help=True, help=__doc__)

DATA = Path("data")


@app.callback()
def main() -> None:
    """recon-engine: reconcile a POS ledger against a processor settlement file."""


@app.command()
def generate(
    out: Path = typer.Option(DATA, help="Output folder."),
    seed: int = typer.Option(gen.DEFAULT_SEED, help="Random seed."),
    profile: str = typer.Option("standard", help="standard or stress."),
) -> None:
    """Write the synthetic ledger, settlement file and ground truth."""
    counts = gen.generate(out, seed, profile)
    for name, n in counts.items():
        typer.echo(f"{name + '.csv':<18} {n:>6} rows")


@app.command()
def run(
    ledger: Path = typer.Option(DATA / "ledger.csv", help="POS ledger CSV."),
    settlement: Path = typer.Option(DATA / "settlement.csv", help="Processor settlement CSV."),
    timings: bool = typer.Option(False, help="Print the time taken by each SQL step."),
) -> None:
    """Reconcile a ledger against a settlement file and print a summary."""
    with db.connect() as conn:
        s = pipeline.run(conn, ledger, settlement)
    typer.echo(f"run {s.run_id}: {s.ledger_rows} ledger rows, {s.settlement_rows} settlement rows")
    for tier in ("auto_cleared", "flagged", "review"):
        typer.echo(f"  {tier:<14} {s.by_tier.get(tier, 0):>6}")
    typer.echo("by reason:")
    for reason, n in s.by_reason.items():
        typer.echo(f"  {reason:<22} {n:>6}")
    if timings:
        for step, ms in s.step_ms.items():
            typer.echo(f"  {step:<34} {ms:8.1f} ms")
    typer.echo(f"finished in {s.total_ms / 1000:.2f} s")


@app.command("eval")
def eval_(
    truth: Path = typer.Option(DATA / "ground_truth.csv", help="Ground truth from the generator."),
    pairs: Path = typer.Option(DATA / "true_pairs.csv", help="Genuine pairs from the generator."),
    out: Path = typer.Option(Path("eval/results.md"), help="Markdown report (and .json)."),
    readme: Path = typer.Option(Path("README.md"), help="README to update between eval markers."),
    update_readme: bool = typer.Option(True, help="Write the summary into the README."),
    strict: bool = typer.Option(False, help="Exit 1 if any goal (G1-G4) is missed."),
) -> None:
    """Score the latest run against the ground truth."""
    with db.connect() as conn:
        r = ev.evaluate(conn, truth, pairs)
    ev.write_outputs(r, out, out.with_suffix(".json"), truth.parent.as_posix())
    if update_readme and readme.exists() and ev.update_readme(readme, r):
        typer.echo(f"updated {readme}")
    typer.echo(ev.summary_table(r))
    typer.echo("")
    typer.echo(ev.codes_table(r))
    typer.echo("")
    typer.echo(ev.goals_table(r))
    typer.echo(f"\nwrote {out}")
    if strict and not r.all_goals_met:
        typer.echo("one or more goals missed", err=True)
        raise typer.Exit(1)


if __name__ == "__main__":
    app()
