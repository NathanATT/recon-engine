"""Command line interface: `recon --help`."""

from __future__ import annotations

from pathlib import Path

import typer

from recon import db, pipeline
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
) -> None:
    """Write the synthetic ledger, settlement file and ground truth."""
    counts = gen.generate(out, seed)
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


if __name__ == "__main__":
    app()
