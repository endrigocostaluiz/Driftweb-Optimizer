"""Unit and HTTP/SSE integration tests for Driftweb Optimizer."""

from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen
import winreg

from optimizer.app import find_app_browser, maybe_elevate_on_startup
from optimizer.config import AppConfig, ConfigStore
from optimizer.controller import OptimizerController, parse_cli_percent
from optimizer.registry_cleaner import (
    RegistryCleaner,
    RegistryIssue,
    extract_command_executable,
    is_safe_orphan_path,
)
from optimizer.server import OptimizerServer
from optimizer.system_info import calculate_health_score, format_bytes, query_recycle_bin, scan_directories
from optimizer.tasks import TaskRegistry, clean_directory_contents, decode_windows_output


class TestConfigStore(unittest.TestCase):
    def test_load_missing_and_corrupt_returns_defaults(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "config.json"
            store = ConfigStore(cfg_path)
            defaults = {"nvidia_cache": True, "sfc_scan": False}

            loaded = store.load(defaults)
            self.assertEqual(loaded.toggles, defaults)

            cfg_path.write_text("{corrupt json", encoding="utf-8")
            loaded_corrupt = store.load(defaults)
            self.assertEqual(loaded_corrupt.toggles, defaults)

    def test_save_and_reload(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "config.json"
            store = ConfigStore(cfg_path)
            defaults = {"nvidia_cache": True, "sfc_scan": False}

            store.save(
                AppConfig(
                    toggles={"nvidia_cache": False, "sfc_scan": True},
                    last_scan_at="07/12 07:40",
                    last_clean_at="07/12 07:45",
                    last_freed_bytes=2048,
                )
            )
            reloaded = store.load(defaults)
            self.assertFalse(reloaded.toggles["nvidia_cache"])
            self.assertTrue(reloaded.toggles["sfc_scan"])
            self.assertEqual(reloaded.last_freed_bytes, 2048)

    def test_frozen_config_resolves_next_to_executable(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake_exe = Path(tmp) / "Driftweb Optimizer.exe"
            with patch.object(sys, "frozen", True, create=True), patch.object(sys, "executable", str(fake_exe)):
                store = ConfigStore()
                self.assertEqual(store.path, Path(tmp).resolve() / "config.json")


class TestScannerAndCleaner(unittest.TestCase):
    def test_scan_and_clean_preserves_root_and_reports_exact_bytes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "cache_root"
            nested = target / "sub"
            nested.mkdir(parents=True)

            f1 = target / "a.bin"
            f2 = nested / "b.bin"
            f1.write_bytes(b"x" * 100)
            f2.write_bytes(b"y" * 250)

            metrics = scan_directories([target])
            self.assertTrue(metrics.exists)
            self.assertEqual(metrics.file_count, 2)
            self.assertEqual(metrics.total_bytes, 350)

            progress_calls: list[tuple[int, int]] = []
            with patch("optimizer.system_info.time.monotonic", side_effect=[0.0, 0.5, 1.0]):
                scan_directories(
                    [target],
                    on_progress=lambda cnt, b: progress_calls.append((cnt, b)),
                )
            self.assertEqual(progress_calls, [(1, 100), (2, 350)])

            freed, deleted, skipped = clean_directory_contents(target)
            self.assertEqual(freed, 350)
            self.assertEqual(deleted, 2)
            self.assertEqual(skipped, 0)
            self.assertTrue(target.exists())
            self.assertEqual(list(target.iterdir()), [])

    def test_scan_skips_symlink_if_supported(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            outside = Path(tmp) / "outside"
            outside.mkdir()
            (outside / "secret.bin").write_bytes(b"z" * 500)

            target = Path(tmp) / "target"
            target.mkdir()
            (target / "local.bin").write_bytes(b"a" * 40)

            link_path = target / "link_dir"
            try:
                os.symlink(outside, link_path, target_is_directory=True)
            except (OSError, NotImplementedError):
                self.skipTest("Symlink creation requires elevated privileges on this Windows host")

            metrics = scan_directories([target])
            self.assertEqual(metrics.file_count, 1)
            self.assertEqual(metrics.total_bytes, 40)

            freed, deleted, _skipped = clean_directory_contents(target)
            self.assertEqual(freed, 40)
            self.assertEqual(deleted, 1)
            self.assertTrue((outside / "secret.bin").exists())


class TestDecodingAndHealth(unittest.TestCase):
    def test_decode_windows_output_variants(self) -> None:
        utf16 = "\ufeffVerificação do sistema concluída".encode("utf-16-le")
        self.assertIn("Verificação", decode_windows_output(utf16))

        utf8 = "Liberação concluída".encode("utf-8")
        self.assertEqual(decode_windows_output(utf8), "Liberação concluída")

        cp850 = "Configuração de IP".encode("cp850")
        self.assertIn("Configura", decode_windows_output(cp850))

    def test_format_bytes_and_health_score(self) -> None:
        self.assertEqual(format_bytes(512), "512 B")
        self.assertEqual(format_bytes(1536), "1,5 KB")

        score_good, label_good, _ = calculate_health_score(0, 40.0, 40.0, False)
        self.assertGreaterEqual(score_good, 85)
        self.assertEqual(label_good, "Ótimo")

        score_bad, _, _ = calculate_health_score(5 * 1024**3, 95.0, 92.0, True)
        self.assertLess(score_bad, score_good)

    def test_registry_contains_all_sixteen_tasks_with_benefits(self) -> None:
        tasks = TaskRegistry.get_tasks()
        self.assertEqual(len(tasks), 16)
        ids = {t.id for t in tasks}
        self.assertEqual(
            ids,
            {
                "nvidia_cache",
                "directx_cache",
                "user_temp",
                "windows_temp",
                "crash_reports",
                "windows_update_cache",
                "recycle_bin",
                "flush_dns",
                "arp_cache",
                "renew_ip",
                "winsock_reset",
                "dism_component_cleanup",
                "dism_restore",
                "sfc_scan",
                "defrag_optimize",
                "registry_cleanup",
            },
        )
        for task in tasks:
            self.assertTrue(task.description.strip(), f"Missing description for {task.id}")
            self.assertTrue(task.benefit.strip(), f"Missing benefit for {task.id}")

    def test_query_recycle_bin_readonly(self) -> None:
        metrics = query_recycle_bin()
        self.assertTrue(metrics.exists)
        self.assertGreaterEqual(metrics.total_bytes, 0)
        self.assertGreaterEqual(metrics.file_count, 0)


class TestRegistryCleaner(unittest.TestCase):
    def test_extract_command_executable(self) -> None:
        self.assertEqual(
            extract_command_executable(r'"C:\Program Files\Demo\app.exe" --silent'),
            r"C:\Program Files\Demo\app.exe",
        )
        self.assertEqual(
            extract_command_executable(r"C:\Tools\helper.exe /auto"),
            r"C:\Tools\helper.exe",
        )
        self.assertIsNone(extract_command_executable("rundll32.exe shell32.dll"))

    def test_is_safe_orphan_path_guards(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            existing = Path(tmp) / "real.exe"
            existing.write_bytes(b"MZ")
            missing = Path(tmp) / "uninstalled_missing.exe"

            self.assertFalse(is_safe_orphan_path(str(existing)))
            self.assertTrue(is_safe_orphan_path(str(missing)))

        # Never flag Windows core dir, UNC paths, or unmounted drive letters
        self.assertFalse(is_safe_orphan_path(r"C:\Windows\System32\missing_test_only.exe"))
        self.assertFalse(is_safe_orphan_path(r"\\fileserver\share\app.exe"))
        self.assertFalse(is_safe_orphan_path(r"Q:\DisconnectedDrive\app.exe"))

    def test_export_backup_writes_valid_reg_file(self) -> None:
        issues = [
            RegistryIssue(
                root_name="HKEY_CURRENT_USER",
                subkey=r"Software\Microsoft\Windows\CurrentVersion\Run",
                value_name="OldApp",
                value_data=r'"C:\OldApp\app.exe" --bg',
                value_type=winreg.REG_SZ,
                missing_target=r"C:\OldApp\app.exe",
                category_label="Inicialização órfã (Run)",
            ),
            RegistryIssue(
                root_name="HKEY_CURRENT_USER",
                subkey=r"Software\Microsoft\Windows NT\CurrentVersion\AppCompatFlags\Compatibility Assistant\Store",
                value_name=r"C:\OldApp\setup.exe",
                value_data=1,
                value_type=winreg.REG_DWORD,
                missing_target=r"C:\OldApp\setup.exe",
                category_label="Assistente",
            ),
            RegistryIssue(
                root_name="HKEY_CURRENT_USER",
                subkey=r"Software\Microsoft\Windows NT\CurrentVersion\AppCompatFlags\Compatibility Assistant\Store",
                value_name=r"C:\OldApp\bin.exe",
                value_data=b"\x01\x02\xab",
                value_type=winreg.REG_BINARY,
                missing_target=r"C:\OldApp\bin.exe",
                category_label="Assistente",
            ),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            backup_path = RegistryCleaner().export_backup(issues, backup_dir=Path(tmp))
            self.assertTrue(backup_path.exists())
            raw = backup_path.read_bytes()
            self.assertTrue(raw.startswith(b"\xff\xfe"))
            text = raw.decode("utf-16-le").lstrip("\ufeff")
            self.assertIn("Windows Registry Editor Version 5.00", text)
            self.assertIn(r"[HKEY_CURRENT_USER\Software\Microsoft\Windows\CurrentVersion\Run]", text)
            self.assertIn('"OldApp"="\\"C:\\\\OldApp\\\\app.exe\\" --bg"', text)
            self.assertIn('=dword:00000001', text)
            self.assertIn('=hex:01,02,ab', text)

    def test_readonly_scan_runs_cleanly(self) -> None:
        issues = RegistryCleaner().scan()
        self.assertIsInstance(issues, list)


class TestControllerAndServer(unittest.TestCase):
    def test_auth_static_assets_toggles_and_presets(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "config.json"
            ctrl = OptimizerController(config_store=ConfigStore(cfg_path))
            srv = OptimizerServer(controller=ctrl, auto_shutdown=False)
            srv.start()
            try:
                # Unauthorized requests must be rejected with 403
                with self.assertRaises(HTTPError) as ctx_root:
                    urlopen(f"{srv.base_url}/")
                self.assertEqual(ctx_root.exception.code, 403)

                with self.assertRaises(HTTPError) as ctx_api:
                    urlopen(f"{srv.base_url}/api/state")
                self.assertEqual(ctx_api.exception.code, 403)

                # Authorized HTML + injected token
                with urlopen(srv.app_url) as resp:
                    self.assertEqual(resp.status, 200)
                    html = resp.read().decode("utf-8")
                    self.assertIn(srv.auth_token, html)

                # Static CSS & JS
                with urlopen(f"{srv.base_url}/styles.css") as resp:
                    self.assertEqual(resp.status, 200)
                    self.assertIn(".module-card", resp.read().decode("utf-8"))

                with urlopen(f"{srv.base_url}/app.js") as resp:
                    self.assertEqual(resp.status, 200)
                    self.assertIn("/api/state", resp.read().decode("utf-8"))

                # Custom ICO favicon served cleanly
                with urlopen(f"{srv.base_url}/favicon.ico") as resp:
                    self.assertEqual(resp.status, 200)
                    self.assertEqual(resp.headers.get("Content-Type"), "image/x-icon")
                    ico_bytes = resp.read()
                    self.assertTrue(ico_bytes.startswith(b"\x00\x00\x01\x00"))

                # Custom PNG brand logo served cleanly
                with urlopen(f"{srv.base_url}/logo.png") as resp:
                    self.assertEqual(resp.status, 200)
                    self.assertEqual(resp.headers.get("Content-Type"), "image/png")
                    png_bytes = resp.read()
                    self.assertTrue(png_bytes.startswith(b"\x89PNG"))

                # Authorized state endpoint
                req_state = Request(
                    f"{srv.base_url}/api/state",
                    headers={"X-Auth-Token": srv.auth_token},
                )
                with urlopen(req_state) as resp:
                    self.assertEqual(resp.status, 200)
                    state_data = json.loads(resp.read().decode("utf-8"))
                    self.assertEqual(len(state_data["tasks"]), 16)
                    self.assertFalse(state_data["has_session_scan"])
                    for task_item in state_data["tasks"]:
                        self.assertTrue(task_item["benefit"])

                # Quick preset enables the 6 safe defaults
                req_quick = Request(
                    f"{srv.base_url}/api/preset",
                    data=json.dumps({"preset": "quick"}).encode("utf-8"),
                    headers={
                        "X-Auth-Token": srv.auth_token,
                        "Content-Type": "application/json",
                    },
                    method="POST",
                )
                with urlopen(req_quick) as resp:
                    quick_data = json.loads(resp.read().decode("utf-8"))
                    self.assertTrue(quick_data["ok"])
                    enabled_quick = {k for k, v in quick_data["toggles"].items() if v}
                    self.assertEqual(
                        enabled_quick,
                        {
                            "nvidia_cache",
                            "directx_cache",
                            "user_temp",
                            "windows_temp",
                            "crash_reports",
                            "flush_dns",
                        },
                    )

                # Preset updates & persistence
                req_preset = Request(
                    f"{srv.base_url}/api/preset",
                    data=json.dumps({"preset": "network"}).encode("utf-8"),
                    headers={
                        "X-Auth-Token": srv.auth_token,
                        "Content-Type": "application/json",
                    },
                    method="POST",
                )
                with urlopen(req_preset) as resp:
                    preset_data = json.loads(resp.read().decode("utf-8"))
                    self.assertTrue(preset_data["ok"])
                    self.assertTrue(preset_data["toggles"]["flush_dns"])
                    self.assertTrue(preset_data["toggles"]["renew_ip"])
                    self.assertFalse(preset_data["toggles"]["user_temp"])

                # Individual toggle
                req_toggle = Request(
                    f"{srv.base_url}/api/toggle",
                    data=json.dumps({"task_id": "user_temp", "enabled": True}).encode("utf-8"),
                    headers={
                        "X-Auth-Token": srv.auth_token,
                        "Content-Type": "application/json",
                    },
                    method="POST",
                )
                with urlopen(req_toggle) as resp:
                    toggle_data = json.loads(resp.read().decode("utf-8"))
                    self.assertTrue(toggle_data["ok"])
                    self.assertTrue(toggle_data["toggles"]["user_temp"])

                reloaded = ConfigStore(cfg_path).load(ctrl.defaults)
                self.assertTrue(reloaded.toggles["user_temp"])
                self.assertTrue(reloaded.toggles["renew_ip"])
            finally:
                srv.stop()

    def test_edge_browser_discovery(self) -> None:
        exe, kind = find_app_browser()
        self.assertIsNotNone(exe)
        self.assertEqual(kind, "edge")
        self.assertTrue(Path(exe).exists())

    def test_icon_asset_valid_header(self) -> None:
        ico_path = Path(__file__).resolve().parent.parent / "assets" / "driftweb-optimizer.ico"
        self.assertTrue(ico_path.exists())
        header = ico_path.read_bytes()[:4]
        self.assertEqual(header, b"\x00\x00\x01\x00")

    def test_maybe_elevate_on_startup_guards_and_fallback(self) -> None:
        with patch("optimizer.app.is_admin", return_value=True), patch(
            "optimizer.app.relaunch_as_admin"
        ) as relaunch_mock:
            self.assertFalse(maybe_elevate_on_startup([]))
            relaunch_mock.assert_not_called()

        with patch("optimizer.app.is_admin", return_value=False), patch(
            "optimizer.app.relaunch_as_admin"
        ) as relaunch_mock:
            self.assertFalse(maybe_elevate_on_startup(["--no-elevate"]))
            relaunch_mock.assert_not_called()

        with patch("optimizer.app.is_admin", return_value=False), patch(
            "optimizer.app.relaunch_as_admin", return_value=True
        ) as relaunch_mock:
            self.assertTrue(maybe_elevate_on_startup([]))
            relaunch_mock.assert_called_once()
            self.assertEqual(relaunch_mock.call_args.kwargs.get("extra_args"), "--no-elevate")

        with patch("optimizer.app.is_admin", return_value=False), patch(
            "optimizer.app.relaunch_as_admin", return_value=False
        ):
            self.assertFalse(maybe_elevate_on_startup([]))

    def test_parse_cli_percent_variants(self) -> None:
        self.assertEqual(parse_cli_percent("[===== 24,5% =====]"), 24.5)
        self.assertEqual(parse_cli_percent("Verificação 68% concluída."), 68.0)
        self.assertEqual(parse_cli_percent("0%"), 0.0)
        self.assertEqual(parse_cli_percent("100.0%"), 100.0)
        self.assertIsNone(parse_cli_percent("Executando ipconfig /flushdns"))


if __name__ == "__main__":
    unittest.main()
