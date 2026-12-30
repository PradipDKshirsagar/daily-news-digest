"""python -m evals snapshot   fetch today's articles for the default topics (network)
python -m evals run [DIR]   write digests in both modes, judge them, save results (Gemini)"""

import argparse
import json
import sys
from pathlib import Path

from news_digest import metrics, summarize, user_config

from . import harness

ROOT = Path(__file__).resolve().parent
DATA, RESULTS = ROOT / "data", ROOT / "results"


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(
        prog="python -m evals", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = parser.add_subparsers(dest="cmd", required=True)
    snap = sub.add_parser("snapshot", help="save today's candidate articles per topic")
    snap.add_argument("-c", "--config", type=Path, default=ROOT.parent / "configs" / "default.yaml")
    run = sub.add_parser("run", help="evaluate agent vs pipeline on a snapshot")
    run.add_argument("data_dir", nargs="?", type=Path, help="snapshot directory (default: newest)")
    run.add_argument("--replay-only", action="store_true", help="fail instead of fetching unrecorded pages")
    run.add_argument("--results-dir", type=Path, help=f"where to write results (default: {RESULTS})")
    args = parser.parse_args(argv)

    import truststore

    truststore.inject_into_ssl()

    if args.cmd == "snapshot":
        profile = user_config.load_file(args.config)
        out = harness.today_dir(DATA)
        harness.snapshot(profile.topics, out)
        print(f"Snapshot saved in {out}")
        return

    data_dir = args.data_dir or max((p for p in DATA.iterdir() if p.is_dir()), default=None)
    if data_dir is None:
        sys.exit("No snapshot found. Run: python -m evals snapshot")
    report = harness.evaluate(data_dir, summarize.make_client(), record=not args.replay_only)
    out = args.results_dir or RESULTS
    out.mkdir(parents=True, exist_ok=True)
    (out / f"{report['date']}.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    md = harness.markdown(report["summary"], report["date"], report["topics"])
    (out / f"{report['date']}.md").write_text(md, encoding="utf-8")
    metrics.write_job_summary(md)
    print("\n" + md)


if __name__ == "__main__":
    main()
