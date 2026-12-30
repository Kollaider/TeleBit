import unittest

from app.telegram_worker import _explicit_username_or_id, _invite_hash, _username_or_id


class ChannelQueryTests(unittest.TestCase):
    def test_username_from_link(self) -> None:
        self.assertEqual(_username_or_id("https://t.me/ZuzuChannel"), "ZuzuChannel")
        self.assertEqual(_username_or_id("@ZuzuChannel"), "ZuzuChannel")
        self.assertEqual(_username_or_id("ZuzuChannel"), "ZuzuChannel")

    def test_invite_hash(self) -> None:
        self.assertEqual(_invite_hash("https://t.me/+AbCdEf123"), "AbCdEf123")
        self.assertEqual(_invite_hash("https://t.me/joinchat/AbCdEf123"), "AbCdEf123")

    def test_title_is_not_username(self) -> None:
        self.assertIsNone(_username_or_id("Zuzu x CH Beta NIC"))
        self.assertIsNone(_explicit_username_or_id("TeleBridge"))
        self.assertEqual(_explicit_username_or_id("@telebridge"), "telebridge")


if __name__ == "__main__":
    unittest.main()
