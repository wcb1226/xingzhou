from pathlib import Path
from types import SimpleNamespace
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "ops"), str(ROOT / "services")]
from organization import drive
from organization.membership import grant
from organization.store import Denied, Store


class SharedDriveContract(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        db = Path(self.temp.name) / "drive.db"
        self.store = Store("sqlite:///" + db.as_posix(), "fiction")
        self.vol = SimpleNamespace(member=1000000, max_file=32768, trash_days=30)
        self.people = {}
        with self.store.tx() as tx:
            for subject in ("a", "b", "c"):
                grant(tx, subject, dict(
                    issuer="fiction", tenant="org", wk="fiction-" + subject, wk_org="fiction",
                    enabled=True, domains=["org"], audiences=["cloud"], model="deepseek-flash",
                ))
                self.people[subject] = tx.get("binding", subject)
            tx.put("team", "g1", dict(
                id="g1", owner="a", title="测试分组", scope="cloud", until=0, revision=1,
                members={"a": {"epoch": 1, "stamp": "sa"}, "b": {"epoch": 1, "stamp": "sb"}},
            ))
            principal = drive.owner_key(dict(self.people["a"], subject="a"))
            self.row = dict(id="f1", principal=principal, owner="a", name="shared.txt", folder="",
                            revision=0, versions=["v1"], grants=[], deleted=0)
            tx.put("drive_file", "f1", self.row)
            tx.put("drive_version", "v1", dict(
                id="v1", file="f1", principal=principal, owner="a", name="shared.txt",
                number=1, size=5, at=1, blocks=["unused"],
            ))

    def tearDown(self):
        self.store.engine.dispose()
        self.temp.cleanup()

    def user(self, subject):
        return dict(self.people[subject], subject=subject)

    def share(self, *, team=None, delivery=None):
        gid = "delivery-grant" if delivery else ("group-grant" if team else "user-grant")
        recipients = {"a": 1, "b": 1}
        stamps = {"a": "sa", "b": "sb"} if team else {}
        g = dict(id=gid, owner="a", scope="cloud", team=team,
                 recipients=recipients, stamps=stamps)
        if delivery:
            g["delivery"] = delivery
        with self.store.tx() as tx:
            row = tx.get("drive_file", "f1")
            drive.share(tx, row, g, "v1")
            tx.put("drive_file", "f1", row)
            if delivery:
                tx.put("team_item", delivery, dict(
                    id=delivery, owner="a", scope="cloud", team=team,
                    recipients=recipients, stamps=stamps, drive_links=[gid], withdrawn=False,
                ))
        return gid

    def add_c_to_group(self):
        with self.store.tx() as tx:
            team = tx.get("team", "g1")
            team["members"]["c"] = {"epoch": 1, "stamp": "sc"}
            tx.put("team", "g1", team)

    def can_download(self, subject, gid):
        try:
            with self.store.read() as tx:
                drive.access(tx, self.user(subject), {"id": "f1", "version": "v1", "grant": gid})
            return True
        except Denied:
            return False

    def shared_ids(self, subject):
        with self.store.read() as tx:
            return [item["id"] for item in drive.listing(tx, self.user(subject), self.vol)["shared"]]

    def test_individual_download_grant(self):
        gid = self.share()
        self.assertTrue(self.can_download("b", gid))
        self.assertFalse(self.can_download("c", gid))
        self.assertEqual(self.shared_ids("b"), ["f1"])
        self.assertEqual(self.shared_ids("c"), [])

    def test_new_group_member_can_download_existing_file(self):
        gid = self.share(team="g1")
        self.assertTrue(self.can_download("b", gid))
        self.add_c_to_group()
        self.assertTrue(self.can_download("c", gid), "current group member must inherit direct group download grant")
        self.assertEqual(self.shared_ids("c"), ["f1"])

    def test_group_grant_listing_does_not_require_an_index(self):
        gid = self.share(team="g1")
        self.add_c_to_group()
        self.assertTrue(self.can_download("c", gid))
        self.assertEqual(self.shared_ids("c"), ["f1"], "group grants must be listed without a separate index")

    def test_owner_leaving_group_does_not_revoke_group_download(self):
        gid = self.share(team="g1")
        with self.store.tx() as tx:
            team = tx.get("team", "g1")
            del team["members"]["a"]
            tx.put("team", "g1", team)
        self.assertTrue(self.can_download("b", gid), "group download grants must survive the uploader leaving the group")

    def test_owner_account_disable_still_denies_group_download(self):
        gid = self.share(team="g1")
        with self.store.tx() as tx:
            grant(tx, "a", tx.get("binding", "a"), False)
        self.assertFalse(self.can_download("b", gid))

    def test_removed_group_member_cannot_download(self):
        gid = self.share(team="g1")
        with self.store.tx() as tx:
            team = tx.get("team", "g1")
            del team["members"]["b"]
            tx.put("team", "g1", team)
        self.assertFalse(self.can_download("b", gid))

    def test_revoke_removes_person_and_group_access(self):
        gid = self.share(team="g1")
        self.add_c_to_group()
        with self.store.tx() as tx:
            drive.drop_grant(tx, tx.get("drive_file", "f1"), gid)
        self.assertFalse(self.can_download("b", gid))
        self.assertFalse(self.can_download("c", gid))
        self.assertEqual(self.shared_ids("c"), [])

    def test_message_delivery_keeps_original_snapshot(self):
        gid = self.share(team="g1", delivery="m1")
        self.add_c_to_group()
        self.assertTrue(self.can_download("b", gid), "original message recipient must keep access")
        self.assertFalse(self.can_download("c", gid), "message delivery must not inherit new members")


if __name__ == "__main__":
    unittest.main()
