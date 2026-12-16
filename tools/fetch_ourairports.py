"""Download the public-domain OurAirports airport database."""

from argparse import ArgumentParser
from pathlib import Path

import requests


AIRPORTS_URL = "https://davidmegginson.github.io/ourairports-data/airports.csv"
DEFAULT_OUTPUT = Path(__file__).resolve().parents[1] / "data" / "navdata" / "airports.csv"


def fetch_ourairports(url: str = AIRPORTS_URL, output: Path | str = DEFAULT_OUTPUT) -> Path:
    destination = Path(output)
    response = requests.get(url, timeout=60)
    response.raise_for_status()
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(response.content)
    return destination


def main() -> None:
    parser = ArgumentParser(description="Download OurAirports airports.csv")
    parser.add_argument("--url", default=AIRPORTS_URL)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    print(fetch_ourairports(args.url, args.output))


if __name__ == "__main__":
    main()
