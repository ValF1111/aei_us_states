import io
import unittest

from monitor import score

HEADER = "date_start,date_end,geo_id,geo_level,category_name,hierarchy_level,metric_id,value\n"
BASE = {state: dict(pop_15_64=100, feb_aui=1, model_aui=1)
        for state in ["US-NY", "US-WY"]}


def row(state, metric="usage_pct", value=1):
    return f"2026-04-01,2026-05-01,{state},subregion,overall,0,{metric},{value}\n"


class ReleaseTests(unittest.TestCase):
    def test_missing_success_still_scores_and_preserves_denominator(self):
        rows = [row("US-NY", value=3), row("US-WY")]
        result = score(io.StringIO(HEADER + "".join(rows)), BASE)
        self.assertEqual([r["actual_aui"] for r in result], [1.5, 0.5])
        self.assertEqual(result[0]["change_since_feb_pct"], 50)
        self.assertAlmostEqual(result[0]["model_error_pct"], -100/3)
        with_optional = HEADER + "".join(rows) + row("US-NY", "task_success_pct")
        self.assertEqual(result, score(io.StringIO(with_optional), BASE))

    def test_missing_required_metric(self):
        with self.assertRaisesRegex(ValueError, "missing usage_pct for US-WY"):
            score(io.StringIO(HEADER + row("US-NY") + row("US-WY", "other")), BASE)

    def test_duplicate(self):
        with self.assertRaisesRegex(ValueError, "duplicate"):
            score(io.StringIO(HEADER + row("US-NY") * 2), BASE)

    def test_renamed_required_column(self):
        with self.assertRaisesRegex(ValueError, "metric_id"):
            score(io.StringIO(HEADER.replace("metric_id", "metric")), BASE)
