import unittest
from datetime import datetime, timezone, timedelta
from src.shared.timezones import NorthAmericanEastern


class EasternFallbackTests(unittest.TestCase):
    def test_utc_conversion_on_dst_boundaries(self):
        eastern = NorthAmericanEastern()
        cases = [
            ('2026-03-08T06:59:00+00:00', '2026-03-08T01:59:00-05:00', 0),
            ('2026-03-08T07:00:00+00:00', '2026-03-08T03:00:00-04:00', 0),
            ('2026-11-01T05:30:00+00:00', '2026-11-01T01:30:00-04:00', 0),
            ('2026-11-01T06:30:00+00:00', '2026-11-01T01:30:00-05:00', 1),
            ('2026-11-01T07:00:00+00:00', '2026-11-01T02:00:00-05:00', 0),
        ]
        for raw, expected, fold in cases:
            instant = datetime.fromisoformat(raw)
            local = instant.astimezone(eastern)
            self.assertEqual(local.isoformat(), expected)
            self.assertEqual(local.fold, fold)
            self.assertEqual(local.astimezone(timezone.utc), instant)

    def test_midnight_before_spring_change_is_still_standard_time(self):
        local = datetime(2026,3,8,0,30,tzinfo=NorthAmericanEastern())
        self.assertEqual(local.utcoffset(),timedelta(hours=-5))

    def test_fold_disambiguates_repeated_hour(self):
        for fold, offset in [(0,-4),(1,-5)]:
            local = datetime(2026,11,1,1,30,tzinfo=NorthAmericanEastern(),fold=fold)
            self.assertEqual(local.utcoffset(),timedelta(hours=offset))
