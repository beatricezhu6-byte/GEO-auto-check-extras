import os
import tempfile
import unittest

from database import initialize_database, record_database_size_sample


class DatabaseGrowthTests(unittest.TestCase):
    def test_daily_sample_reports_growth_from_previous_day(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "geo.db")
            initialize_database(path)
            first = record_database_size_sample(path, "2026-11-09")
            with open(path, "ab") as handle:
                handle.write(b"x" * 4096)
            second = record_database_size_sample(path, "2026-11-10")
            self.assertEqual(0, first["growth_bytes"])
            self.assertGreater(second["growth_bytes"], 0)


if __name__ == "__main__":
    unittest.main()
