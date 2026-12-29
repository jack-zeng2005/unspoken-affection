import unittest
from types import SimpleNamespace
from unittest import mock

from wuyan_desktop import auto_ui, ui


class _Var:
    def __init__(self, value):
        self.value = value

    def get(self):
        return self.value


class _FakeSetup:
    def __init__(self):
        self.app = SimpleNamespace(cfg={})
        self.my_view_var = _Var("暗恋对象")
        self.their_view_var = _Var("普通朋友")
        self.goal_var = _Var("拉近关系")
        self.steps = []

    def _contact_name(self):
        return "小夏"

    def _show_step(self, step):
        self.steps.append(step)


class _FakeSession:
    _CONTEXT_KEYS = ("my_view_of_them", "their_view_of_me", "goal")

    def __init__(self):
        self.app = SimpleNamespace(cfg={})


class _FakeSettingsDialog:
    config_source = {}
    result = None
    destroyed = False
    _testing = False

    def _validate(self):
        return "https://example.com/v1", "demo-model", "sk-test", "", False

    def destroy(self):
        self.destroyed = True


class RelationshipNextTests(unittest.TestCase):
    def test_save_permission_failure_does_not_block_next_step(self):
        fake = _FakeSetup()
        error = PermissionError(13, "Permission denied", "config.tmp")
        with mock.patch.object(auto_ui, "save_config", side_effect=error), \
                mock.patch.object(auto_ui.messagebox, "showwarning") as warning:
            auto_ui.AutoSetupDialog._relationship_next(fake)
        self.assertEqual(fake.app.cfg["auto_my_view"], "暗恋对象")
        self.assertEqual(fake.app.cfg["auto_their_view"], "普通朋友")
        self.assertEqual(fake.app.cfg["auto_goal"], "拉近关系")
        self.assertEqual(fake.app.cfg["auto_contact"], "小夏")
        self.assertEqual(fake.steps, [3])
        warning.assert_called_once()

    def test_save_success_moves_to_next_step_without_warning(self):
        fake = _FakeSetup()
        with mock.patch.object(auto_ui, "save_config") as save, \
                mock.patch.object(auto_ui.messagebox, "showwarning") as warning:
            auto_ui.AutoSetupDialog._relationship_next(fake)
        save.assert_called_once_with(fake.app.cfg)
        warning.assert_not_called()
        self.assertEqual(fake.steps, [3])

    def test_repeated_save_failure_only_warns_once(self):
        fake = _FakeSetup()
        error = PermissionError(13, "Permission denied", "config.tmp")
        with mock.patch.object(auto_ui, "save_config", side_effect=error), \
                mock.patch.object(auto_ui.messagebox, "showwarning") as warning:
            auto_ui.AutoSetupDialog._relationship_next(fake)
            auto_ui.AutoSetupDialog._relationship_next(fake)
        self.assertEqual(fake.steps, [3, 3])
        warning.assert_called_once()

    def test_context_persist_failure_still_updates_in_memory_settings(self):
        session = _FakeSession()
        error = PermissionError(13, "Permission denied", "config.tmp")
        ctx = {"my_view_of_them": "朋友", "their_view_of_me": "好朋友", "goal": "保持联系"}
        with mock.patch.object(auto_ui, "save_config", side_effect=error):
            result = auto_ui.AutoSessionWindow._persist_context(session, "小夏", ctx)
        self.assertIs(result, error)
        self.assertEqual(session.app.cfg["auto_contexts"]["小夏"], ctx)
        self.assertEqual(session.app.cfg["auto_target"], "小夏")
        self.assertEqual(session.app.cfg["auto_my_view"], "朋友")

    def test_model_settings_can_continue_when_config_is_read_only(self):
        dialog = _FakeSettingsDialog()
        error = PermissionError(13, "Permission denied", "config.tmp")
        with mock.patch.object(ui, "save_config", side_effect=error), \
                mock.patch.object(ui.messagebox, "showwarning") as warning:
            ui.SettingsDialog._save(dialog)
        warning.assert_called_once()
        self.assertTrue(dialog.destroyed)
        self.assertEqual(dialog.result["api_key"], "sk-test")
        self.assertFalse(dialog.result["persisted"])


if __name__ == "__main__":
    unittest.main()
