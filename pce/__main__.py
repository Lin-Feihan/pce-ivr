import argparse
from pathlib import Path

from .engine import certify
from .models import VerificationContext


def main():
    parser = argparse.ArgumentParser(
        description="Certify structured financial fields offline"
    )
    parser.add_argument("cases", type=Path, nargs="+")
    parser.add_argument("--out", type=Path, default=Path("history"))
    args = parser.parse_args()
    args.out.mkdir(exist_ok=True, parents=True)
    for path in args.cases:
        h = certify(VerificationContext.model_validate_json(path.read_bytes()))
        dest = args.out / (h.run_id + ".json")
        with dest.open("x", encoding="utf8") as stream:
            stream.write(h.model_dump_json(indent=2))
        print(
            h.request.case_id,
            {n: d.decision for n, d in h.final.items()},
            h.stop_reason,
            dest,
        )


if __name__ == "__main__":
    main()
