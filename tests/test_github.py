"""The GitHub connector: an event is proven before it is read, and told in words."""

import hashlib
import hmac
import json
import unittest

from connectors import github


def signature(secret, body):
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


class ReadTest(unittest.TestCase):
    def refused(self, *given):
        with self.assertRaises(github.GitHubError) as error:
            github.read(*given)
        return error.exception.status

    def test_nothing_is_read_before_the_signature_is_proven(self):
        body = b"not json"
        self.assertEqual(self.refused("secret", "push", "d-1", body, None), 401)
        self.assertEqual(self.refused("secret", "push", "d-1", body, signature("another", body)), 401)
        self.assertEqual(self.refused("secret", "push", "d-1", body, signature("secret", body)), 400)

    def test_a_proven_event_is_read_and_one_not_followed_is_not(self):
        body = json.dumps({"zen": "x"}).encode()
        self.assertEqual(github.read("secret", "ping", "d-1", body, signature("secret", body)), {"zen": "x"})
        self.assertIsNone(github.read("secret", "star", "d-1", body, signature("secret", body)))
        self.assertEqual(self.refused("secret", "ping", "", body, signature("secret", body)), 400)


class WordsTest(unittest.TestCase):
    def test_a_merged_pull_request_is_not_just_closed(self):
        for merged, word in ((True, "merged"), (False, "closed")):
            data = {"action": "closed", "repository": {"full_name": "a/b"},
                    "pull_request": {"number": 7, "title": "Trim", "body": "For t_abc123", "merged": merged, "head": {"ref": "trim"}}}
            seen = github.happened("pull_request", data)
            self.assertEqual((seen.what, seen.title, seen.said), (f"{word} PR #7 in a/b", "Trim", "Trim For t_abc123 trim"))

    def test_what_is_not_followed_is_not_told(self):
        self.assertIsNone(github.happened("issues", {"action": "labeled"}))
        self.assertIsNone(github.happened("issue_comment", {"action": "deleted"}))

    def test_outside_text_is_flat_and_short(self):
        self.assertEqual(github.outside("two\n\nlines"), "two lines")
        self.assertEqual(len(github.outside("x" * 1000)), github.OUTSIDE)


if __name__ == "__main__":
    unittest.main()
