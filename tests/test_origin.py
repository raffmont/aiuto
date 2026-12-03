"""Origin checks for a deployment reached at a public address and through a tunnel. Synthetic origins."""
import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import HTTPException

from backend.auth import allowed_origins, same_origin, secure_cookies
from backend.sso import public_origin

PUBLIC = "http://192.0.2.10:8270"
TUNNEL = "http://localhost:8270"


def request(origin):
    return SimpleNamespace(headers={"origin": origin} if origin else {})


class OriginTests(unittest.TestCase):
    def test_single_origin_is_unchanged(self):
        with patch.dict(os.environ, {"AIUTO_ORIGIN": TUNNEL}):
            same_origin(request(TUNNEL))
            with self.assertRaises(HTTPException) as refused:
                same_origin(request(PUBLIC))
            self.assertEqual(refused.exception.status_code, 403)

    def test_listed_origins_are_each_accepted_and_others_refused(self):
        with patch.dict(os.environ, {"AIUTO_ORIGIN": f"{PUBLIC}, {TUNNEL}/"}):
            self.assertEqual(allowed_origins(), [PUBLIC, TUNNEL])
            same_origin(request(PUBLIC))
            same_origin(request(TUNNEL))
            for origin in ("http://localhost:8780", "http://192.0.2.10:8270.example", None, ""):
                with self.assertRaises(HTTPException):
                    same_origin(request(origin))

    def test_primary_origin_sets_cookies_and_sso_callback(self):
        with patch.dict(os.environ, {"AIUTO_ORIGIN": f"https://aiuto.example,{TUNNEL}"}):
            self.assertTrue(secure_cookies())
            self.assertEqual(public_origin(), "https://aiuto.example")
        with patch.dict(os.environ, {"AIUTO_ORIGIN": f"{TUNNEL},https://aiuto.example"}):
            self.assertFalse(secure_cookies())
            self.assertEqual(public_origin(), TUNNEL)
        with patch.dict(os.environ, {"AIUTO_ORIGIN": f"{PUBLIC},{TUNNEL}"}):
            with self.assertRaises(ValueError):
                public_origin()


if __name__ == "__main__":
    unittest.main()
