import json
import unittest

import fx


def good(_url: str) -> bytes:
    rates = {c: 2.0 for c in ("EUR", "GBP", "KES", "UGX", "TZS", "NGN", "GHS", "ZAR", "INR", "JPY")}
    rates["USD"] = 1.0
    return json.dumps({"result": "success", "rates": rates}).encode()


def timed_out(_url: str) -> bytes:
    raise TimeoutError("timed out")


class TestRateFailures(unittest.TestCase):
    def setUp(self) -> None:
        fx.reset_cache()
        self.addCleanup(fx.reset_cache)

    def test_timeout_with_nothing_cached_uses_sample_rates(self) -> None:
        self.assertFalse(fx.get_rates(timed_out, now=lambda: 0)["live"])

    def test_bad_response_uses_sample_rates(self) -> None:
        self.assertFalse(fx.get_rates(lambda _: b"<html>error</html>", now=lambda: 0)["live"])

    def test_keeps_recent_real_rates_when_refresh_fails(self) -> None:
        fx.get_rates(good, now=lambda: 0)
        later = fx.get_rates(timed_out, now=lambda: fx.CACHE_SECONDS + 1)
        self.assertEqual((later["stale"], later["rates"]["KES"]), (True, 2.0))
        old = fx.get_rates(timed_out, now=lambda: fx.STALE_SECONDS + 1000)
        self.assertFalse(old["live"])

    def test_others_do_not_wait_for_a_slow_request(self) -> None:
        inner = []

        def slow(url: str) -> bytes:
            inner.append(fx.get_rates(timed_out, now=lambda: 0))  # arrives mid-request
            return good(url)

        self.assertTrue(fx.get_rates(slow, now=lambda: 0)["live"])
        self.assertFalse(inner[0]["live"])


if __name__ == "__main__":
    unittest.main()