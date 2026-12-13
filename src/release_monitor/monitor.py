"""Score a monthly Claude.ai Economic Index CSV against frozen February forecasts."""
import argparse
import csv
import io
import math
import sys
import tempfile
from collections import defaultdict
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from urllib.request import urlopen
from urllib.error import URLError

REFERENCE = Path(__file__).with_name("february.csv")
COLUMNS = {"date_start", "date_end", "geo_id", "geo_level", "category_name",
           "hierarchy_level", "metric_id", "value"}


@contextmanager
def open_release(source):
    if source.startswith("https://"):
        with urlopen(source, timeout=90) as response:
            with io.TextIOWrapper(response, encoding="utf-8-sig", newline="") as stream:
                yield stream
    else:
        with open(source, encoding="utf-8-sig", newline="") as stream:
            yield stream


def score(stream, reference):
    reader = csv.DictReader(stream)
    missing = COLUMNS.difference(reader.fieldnames or [])
    if missing:
        raise ValueError("Missing monthly CSV columns: " + ", ".join(sorted(missing)))

    periods = defaultdict(dict)
    success_ids = defaultdict(set)
    for row in reader:
        state = row["geo_id"]
        if (state not in reference or row["geo_level"] != "subregion"
                or row["category_name"] != "overall" or row["hierarchy_level"] != "0"):
            continue
        period = (row["date_start"], row["date_end"])
        usage = periods[period]
        metric = row["metric_id"]
        if metric.startswith("task_success"):
            success_ids[period].add(metric)
        if metric != "usage_pct":
            continue
        if state in usage:
            raise ValueError(f"{period}: duplicate usage_pct for {state}")
        value = float(row["value"])
        if not math.isfinite(value) or value <= 0:
            raise ValueError(f"{period}: invalid usage_pct for {state}: {value}")
        usage[state] = value

    if not periods:
        raise ValueError("No matching US state rows in monthly Claude.ai schema")
    total_pop = sum(float(r["pop_15_64"]) for r in reference.values())
    result = []
    for (start, end), usage in sorted(periods.items()):
        first = date.fromisoformat(start)
        last = date.fromisoformat(end)
        if first <= date(2026, 2, 12):
            raise ValueError(f"{start}: expected an evaluation period after training")
        if first.day != 1 or last.day != 1 or (last.year-first.year)*12 + last.month-first.month != 1:
            raise ValueError(f"{start}/{end}: expected one full calendar month")
        missing = reference.keys() - usage.keys()
        if missing:
            raise ValueError(f"{start}: missing usage_pct for " + ", ".join(sorted(missing)))
        total_usage = sum(usage.values())
        for state, base in sorted(reference.items()):
            actual = (usage[state] / total_usage) / (float(base["pop_15_64"]) / total_pop)
            feb, model = float(base["feb_aui"]), float(base["model_aui"])
            result.append(dict(month=start, state=state, actual_aui=actual,
                               model_aui=model, feb_baseline_aui=feb,
                               model_error_pct=100*(model/actual-1),
                               baseline_error_pct=100*(feb/actual-1),
                               change_since_feb_pct=100*(actual/feb-1),
                               model_log_error=math.log(model/actual),
                               baseline_log_error=math.log(feb/actual)))
        fields = ", ".join(sorted(success_ids[start, end])) or "absent"
        print(f"{start}: {len(usage)} territories; task_success metrics: {fields}")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("release", help="Monthly Claude.ai CSV: HTTPS download URL or local path")
    parser.add_argument("--out", type=Path, default=Path("state_report.csv"))
    args = parser.parse_args()
    with REFERENCE.open() as f:
        reference = {r["geo_id"]: r for r in csv.DictReader(f)}
    with open_release(args.release) as stream:
        rows = score(stream, reference)
    for month in sorted({r["month"] for r in rows}):
        batch = [r for r in rows if r["month"] == month]
        for model in ["model", "baseline"]:
            mae = sum(abs(r[model + "_log_error"]) for r in batch) / len(batch)
            print(f"{month} {model} MAE (log): {mae:.3f}")
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="",
                                     dir=args.out.parent, delete=False) as f:
        tmp = Path(f.name)
    try:
        with tmp.open("w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=rows[0].keys())
            writer.writeheader()
            writer.writerows(rows)
        tmp.replace(args.out)
    finally:
        tmp.unlink(missing_ok=True)
    print(f"Saved {len(rows)} rows to {args.out}")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, URLError, csv.Error) as exc:
        sys.exit(str(exc))
