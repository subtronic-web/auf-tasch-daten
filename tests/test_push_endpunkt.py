"""AUF-19: Der Push-Bot sendet nur an bekannte Push-Dienste. Aufruf: python3 -m unittest discover -s tests"""
import importlib.util, pathlib, unittest

spec = importlib.util.spec_from_file_location("push_bot", pathlib.Path(__file__).parents[1] / "scripts" / "push_bot.py")
push_bot = importlib.util.module_from_spec(spec)
spec.loader.exec_module(push_bot)


class Endpunkt(unittest.TestCase):
    def test_erlaubte_dienste(self):
        for url in ["https://fcm.googleapis.com/fcm/send/abc:APA91b",
                    "https://web.push.apple.com/QGuQyavXutnMH",
                    "https://updates.push.services.mozilla.com/wpush/v2/gAAAA",
                    "https://wns2-par02p.notify.windows.com/w/?token=BQYAAA",
                    "https://fcm.googleapis.com:443/fcm/send/x"]:
            self.assertTrue(push_bot.erlaubter_endpunkt(url), url)

    def test_abgelehnt(self):
        for url in [None, "", "http://fcm.googleapis.com/fcm/send/x", "https://evil.example/hook",
                    "https://fcm.googleapis.com.evil.example/x", "https://169.254.169.254/latest",
                    "https://localhost/x", "https://fcm.googleapis.com:8443/x",
                    "https://user:pw@fcm.googleapis.com/x", "https://fcm.googleapis.com/",
                    "https://notify.windows.com/x", "https://web.push.apple.com/a b",
                    "https://evilnotify.windows.com.example/x", "https://x" + "a" * 5000]:
            self.assertFalse(push_bot.erlaubter_endpunkt(url), url)

    def test_sende_ueberspringt_fremde_adresse(self):
        self.assertEqual(push_bot.sende({"endpoint": "https://evil.example/hook", "keys": {}}, {}, "x"), "ungueltig")


if __name__ == "__main__":
    unittest.main()
