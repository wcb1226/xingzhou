from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
CLIENT = (ROOT / "extensions/crew/client.js").read_text(encoding="utf-8")


class SharedDriveUiContract(unittest.TestCase):
    def test_upload_and_download_permission_labels(self):
        self.assertIn("上传到共享云盘", CLIENT)
        self.assertIn("下载权限", CLIENT)
        self.assertIn("我可下载的", CLIENT)
        self.assertIn("我上传的", CLIENT)

    def test_group_membership_message_matches_live_access(self):
        self.assertIn("分组按下载时的成员身份判断", CLIENT)
        self.assertNotIn("新加入小组的人不能自动查看", CLIENT)

    def test_no_ai_or_mcp_download_endpoint_was_added(self):
        self.assertNotIn("mcp__drive", CLIENT)
        self.assertNotIn("knowledge_search", CLIENT)
        self.assertNotIn("模型下载", CLIENT)


if __name__ == "__main__":
    unittest.main()
