"""Command line interface: `recon --help`."""

from __future__ import annotations

from pathlib import Path

import typer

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


if __name__ == "__main__":
    app()
