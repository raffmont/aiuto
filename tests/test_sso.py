"""Synthetic OIDC tokens and keys. No institutional credentials or requests."""
import time
import unittest
from uuid import uuid4

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa

from backend.sso import Provider, validated_subject


class AcademicIdentityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        cls.jwk = dict(jwt.algorithms.RSAAlgorithm.to_jwk(cls.key.public_key(), as_dict=True), kid="test")
        cls.google = Provider("google", "academic.example", "example-client", "", "https://accounts.google.com", "", "", "")
        tenant = str(uuid4())
        cls.microsoft = Provider("microsoft", tenant, "example-client", "", f"https://login.microsoftonline.com/{tenant}/v2.0",
                                 "", "", "")
        cls.oid = str(uuid4())

    def identity(self, config, **changes):
        now = int(time.time())
        claims = {"iss": config.issuer, "sub": "synthetic-subject", "aud": config.client_id,
                  "exp": now + 90, "iat": now, "nonce": "synthetic-nonce"}
        if config.name == "microsoft":
            claims.update(tid=config.tenant, ver="2.0", oid=self.oid)
        else:
            claims["hd"] = config.tenant
        claims.update(changes)
        token = jwt.encode(claims, self.key, algorithm="RS256", headers={"kid": "test"})
        return validated_subject(config, token, [self.jwk], "synthetic-nonce")

    def test_academic_subjects(self):
        self.assertEqual(self.identity(self.google), "synthetic-subject")
        self.assertEqual(self.identity(self.microsoft), self.oid)

    def test_rejects_wrong_domain_tenant_issuer_audience_nonce_and_expiry(self):
        cases = [(self.google, {"hd": "other.example"}), (self.microsoft, {"tid": str(uuid4())}),
                 (self.microsoft, {"iss": self.google.issuer}), (self.google, {"aud": "other"}),
                 (self.google, {"nonce": "other"}), (self.google, {"exp": 0}),
                 (self.google, {"aud": ["example-client", "other"]})]
        for config, changes in cases:
            with self.subTest(changes=changes), self.assertRaises((ValueError, jwt.PyJWTError)):
                self.identity(config, **changes)

    def test_rejects_wrong_signing_algorithm(self):
        token = jwt.encode({}, "0" * 32, algorithm="HS256", headers={"kid": "test"})
        with self.assertRaises(jwt.PyJWTError):
            validated_subject(self.google, token, [self.jwk], "synthetic-nonce")
