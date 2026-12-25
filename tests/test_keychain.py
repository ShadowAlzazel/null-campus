"""The keeper's own key: signed at home, checked by the building."""

import os
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from building import keychain
from kinds.hotel.building import Hotel


class KeychainTest(unittest.TestCase):
    """A keeper key made at home: the building holds only its public half, and the key never travels."""

    def setUp(self):
        self.keychain = keychain
        keychain._spent.clear()
        self.key, self.public = keychain.new()

    def handler(self, method, path, body=b"", **headers):
        return SimpleNamespace(command=method, path=path, headers=headers, raw_body=lambda: body)

    def test_a_signature_is_for_one_request_at_one_building_once(self):
        k = self.keychain
        self.assertEqual(k.public_of(self.key), self.public)
        signed = k.sign(self.key, "w_1234abcd", "POST", "/api/keeper/reviewers", b'{"name": "Alo"}')
        good = lambda: self.handler("POST", "/api/keeper/reviewers", b'{"name": "Alo"}', **signed)  # noqa: E731
        self.assertFalse(k.verified(self.public, "w_other123", good()))  # another building
        self.assertFalse(k.verified(self.public, "w_1234abcd", self.handler("POST", "/api/keeper/reviewers", b'{"name": "Eve"}', **signed)))
        self.assertFalse(k.verified(self.public, "w_1234abcd", self.handler("POST", "/api/keeper/policy", b'{"name": "Alo"}', **signed)))
        self.assertFalse(k.verified(k.new()[1], "w_1234abcd", good()))  # another keeper's public half
        self.assertTrue(k.verified(self.public, "w_1234abcd", good()))
        self.assertFalse(k.verified(self.public, "w_1234abcd", good()))  # replayed
        stale = k.sign(self.key, "w_1234abcd", "GET", "/api/keeper/state", moment=int(time.time()) - 600)
        self.assertFalse(k.verified(self.public, "w_1234abcd", self.handler("GET", "/api/keeper/state", **stale)))
        fresh = k.sign(self.key, "w_1234abcd", "GET", "/api/keeper/state")
        with mock.patch.dict(os.environ, {"NULLCOLONY_ASSUME_P_EQ_NP": "1"}):
            self.assertFalse(k.verified(self.public, "w_1234abcd", self.handler("GET", "/api/keeper/state", **fresh)))
        self.assertFalse(k.verified(None, "w_1234abcd", self.handler("GET", "/api/keeper/state", **fresh)))
        # The same request twice in one second: two signatures, both good once.
        twice = [k.sign(self.key, "w_1234abcd", "GET", "/api/keeper/state", moment=int(time.time())) for _ in range(2)]
        self.assertNotEqual(twice[0][k.SIGN], twice[1][k.SIGN])
        for signed in twice:
            self.assertTrue(k.verified(self.public, "w_1234abcd", self.handler("GET", "/api/keeper/state", **signed)))
        nonce_swapped = {**twice[0], k.NONCE: twice[1][k.NONCE]}
        self.assertFalse(k.verified(self.public, "w_1234abcd", self.handler("GET", "/api/keeper/state", **nonce_swapped)))

    def test_keys_are_checked_as_they_are_read(self):
        k = self.keychain
        for bad in ("", "nck_short", self.public, "nckp_" + "A" * 43):
            with self.assertRaises((k.KeychainError, ValueError)):
                k.sign(bad, "w_1234abcd", "GET", "/api/keeper/state")
        with self.assertRaises((k.KeychainError, ValueError)):
            k.check_public(self.key)
        with mock.patch.dict(os.environ, {"HOTEL_KEEPER_PUBLIC": "nckp_typo"}, clear=True):
            with self.assertRaises(RuntimeError):
                Hotel().keeper_public()


if __name__ == "__main__":
    unittest.main()
