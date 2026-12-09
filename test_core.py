import unittest
from datetime import datetime, timedelta, timezone
from giftradar.core import templates as T, filters as F, subscriptions as S, payments as P
from giftradar.core.ratelimit import SlidingLimiter
from giftradar.core.listing import ListingData


class TemplateTests(unittest.TestCase):
    def test_render(self):
        txt = "Привет! {gift} #{number} за {price} TON"
        out = T.render(txt, {"gift": "Plush Pepe", "number": 7, "price": 12.5})
        self.assertEqual(out, "Привет! Plush Pepe #7 за 12.5 TON")

    def test_missing_not_invented(self):
        self.assertEqual(T.render("{owner}", {}), T.MISSING)

    def test_unknown_var_rejected(self):
        with self.assertRaises(T.TemplateError):
            T.validate("a", "hi {hacker}")

    def test_limit_12(self):
        self.assertTrue(T.can_add(11))
        self.assertFalse(T.can_add(12))

    def test_validate_name_empty(self):
        with self.assertRaises(T.TemplateError):
            T.validate("  ", "x")


class FilterTests(unittest.TestCase):
    L = {"gift_title": "Plush Pepe", "model": "Diamond", "number": 50,
         "price_ton": 20.0, "seller_username": "bob"}

    def test_parse_example(self):
        f = F.parse("model=Diamond min=10 max=100")
        self.assertEqual((f.model, f.min_price, f.max_price), ("Diamond", 10.0, 100.0))
        self.assertTrue(F.matches(f, self.L))

    def test_price_out_of_range(self):
        self.assertFalse(F.matches(F.parse("max=5"), self.L))

    def test_unknown_price_does_not_match_price_filter(self):
        self.assertFalse(F.matches(F.parse("min=1"), {**self.L, "price_ton": None}))

    def test_bad_input(self):
        for bad in ("min=abc", "foo=1", "min", "min=10 max=1"):
            with self.assertRaises(F.FilterError):
                F.parse(bad)

    def test_number_range_and_seller(self):
        self.assertTrue(F.matches(F.parse("nmin=10 nmax=60 seller=@Bob"), self.L))
        self.assertFalse(F.matches(F.parse("nmax=10"), self.L))

    def test_empty(self):
        self.assertTrue(F.parse("").is_empty())


class SubscriptionTests(unittest.TestCase):
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)

    def test_new(self):
        self.assertEqual(S.extend(None, 30, self.now), self.now + timedelta(days=30))

    def test_extend_active_stacks(self):
        cur = self.now + timedelta(days=5)
        self.assertEqual(S.extend(cur, 10, self.now), cur + timedelta(days=10))

    def test_expired_restarts_from_now(self):
        cur = self.now - timedelta(days=5)
        self.assertEqual(S.extend(cur, 10, self.now), self.now + timedelta(days=10))

    def test_is_active_and_expiry(self):
        self.assertFalse(S.is_active(self.now - timedelta(seconds=1), self.now))
        self.assertTrue(S.is_active(self.now + timedelta(seconds=1), self.now))

    def test_bad_days(self):
        with self.assertRaises(ValueError):
            S.extend(None, 0)


ME = P.to_friendly("0:" + "ab" * 32)
OTHER = P.to_friendly("0:" + "cd" * 32)
T0 = 1_800_000_000


class PaymentTests(unittest.TestCase):
    exp = P.Expected(ME, P.ton_to_nano("5"), "GR-123", not_before=T0)
    ok = P.Tx("h1", ME, 5_000_000_000, "GR-123", True, T0 + 5)

    def r(self, **kw):
        import dataclasses
        return P.verify(dataclasses.replace(self.ok, **kw), self.exp, set()).reason

    def test_ok(self):
        self.assertTrue(P.verify(self.ok, self.exp, set()).ok)

    def test_ok_with_other_address_format(self):
        raw = "0:" + "AB" * 32
        self.assertEqual(self.r(destination=raw), "verified")
        self.assertEqual(self.r(destination=P.to_friendly("0:" + "ab" * 32, bounceable=True)), "verified")

    def test_replay(self):
        self.assertEqual(P.verify(self.ok, self.exp, {"h1"}).reason, "transaction_already_used")

    def test_failures(self):
        self.assertEqual(P.verify(None, self.exp, set()).reason, "transaction_not_found")
        self.assertEqual(self.r(success=False), "transaction_failed")
        self.assertEqual(self.r(destination=OTHER), "wrong_destination")
        self.assertEqual(self.r(destination="garbage"), "invalid_address")
        self.assertEqual(self.r(amount_nano=4_999_999_999), "amount_too_low")
        self.assertEqual(self.r(comment="other"), "memo_mismatch")
        self.assertEqual(self.r(comment=""), "memo_mismatch")
        self.assertEqual(self.r(utime=T0 - 1), "transaction_too_old")

    def test_overpay_ok(self):
        self.assertEqual(self.r(amount_nano=9_000_000_000), "verified")

    def test_empty_memo_never_matches(self):
        e = P.Expected(ME, 1, "", 0)
        self.assertFalse(P.verify(P.Tx("h", ME, 1, "", True, 1), e, set()).ok)

    def test_address_normalize_and_crc(self):
        self.assertEqual(P.normalize_address(ME), "0:" + "ab" * 32)
        bad = ME[:-2] + ("AA" if ME[-2:] != "AA" else "BB")
        with self.assertRaises(P.AddressError):
            P.normalize_address(bad)

    def test_nano_precision(self):
        self.assertEqual(P.ton_to_nano("0.1"), 100_000_000)


class TonParseTests(unittest.TestCase):
    """Образец ответа построен по документации toncenter v3 вручную (НЕ записан с реальной сети)."""
    DATA = {"transactions": [
        {"hash": "H1", "now": T0 + 10, "account": ME, "description": {"aborted": False},
         "in_msg": {"source": OTHER, "destination": ME, "value": "5000000000",
                    "message_content": {"decoded": {"type": "text_comment", "comment": "GR-123"}}}},
        {"hash": "H2", "now": T0, "account": ME, "description": {"aborted": True},
         "in_msg": {"source": OTHER, "destination": ME, "value": "1", "message_content": {}}},
        {"hash": "H3", "now": T0, "account": ME, "description": {"aborted": False},
         "in_msg": {"source": None, "destination": ME, "value": "9"}},
        {"hash": "H4", "now": T0, "account": ME, "description": {},
         "in_msg": {"source": OTHER, "destination": ME, "value": "5000000000"}},
    ]}

    def test_parse(self):
        from giftradar.ton.client import parse_transactions
        txs = parse_transactions(self.DATA)
        self.assertEqual([t.hash for t in txs], ["H1", "H2", "H4"])   # H3 — внешнее сообщение
        self.assertTrue(txs[0].success and txs[0].comment == "GR-123" and txs[0].amount_nano == 5_000_000_000)
        self.assertFalse(txs[1].success)
        self.assertFalse(txs[2].success)    # нет данных об успехе -> не доверяем

    def test_parsed_tx_verifies(self):
        from giftradar.ton.client import parse_transactions
        tx = parse_transactions(self.DATA)[0]
        exp = P.Expected(ME, 5_000_000_000, "GR-123", T0)
        self.assertTrue(P.verify(tx, exp, set()).ok)


class MiscTests(unittest.TestCase):
    def test_limiter(self):
        t = [0.0]
        lim = SlidingLimiter(2, 10, clock=lambda: t[0])
        self.assertTrue(lim.allow(1)); self.assertTrue(lim.allow(1))
        self.assertFalse(lim.allow(1)); self.assertTrue(lim.allow(2))
        t[0] = 11
        self.assertTrue(lim.allow(1))

    def test_dedupe_key(self):
        a = ListingData("tg", "abc"); b = ListingData("tg", "abc", price_ton=9)
        self.assertEqual(a.dedupe_key, b.dedupe_key)


if __name__ == "__main__":
    unittest.main()
