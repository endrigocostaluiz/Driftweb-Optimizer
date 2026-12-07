"""Unit and HTTP/SSE integration tests for Driftweb Optimizer."""

from __future__ import annotations

from http.server import BaseHTTPRequestHandler, HTTPServer
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen
import winreg

from optimizer.app import find_app_browser, maybe_elevate_on_startup
from optimizer.config import AppConfig, ConfigStore
from optimizer.controller import OptimizerController, classify_log_level, parse_cli_percent
from optimizer.models import OptimizationTask, ScanMetrics, TaskCategory, TaskResult, TaskStatus
from optimizer.registry_cleaner import (
    RegistryCleaner,
    RegistryIssue,
    extract_command_executable,
    is_safe_orphan_path,
)
from optimizer.server import OptimizerServer
from optimizer.startup_manager import is_startup_approved_enabled, set_startup_app_enabled
from optimizer.system_info import (
    _parse_powercfg_list,
    calculate_health_score,
    explain_health_score,
    format_bytes,
    get_power_plan_info,
    get_top_ram_processes,
    is_protected_runtime_path,
    query_recycle_bin,
    relaunch_as_admin,
    scan_directories,
    strip_pyinstaller_env,
)
from optimizer.tasks import (
    TaskRegistry,
    TaskRunner,
    _get_browser_cache_dirs,
    clean_directory_contents,
    clean_thumbcache_files,
    decode_windows_output,
    run_command_streaming,
    scan_thumbcache_files,
)
from optimizer.updater import (
    ReleaseInfo,
    build_updater_ps1,
    can_self_update,
    check_for_update,
    download_installer_update,
    download_update,
    is_installed_app,
    is_newer_version,
    launch_installer_update,
    launch_replace_and_restart,
    parse_expected_sha256,
    parse_version,
    select_installer_asset,
    select_release_assets,
)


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

    def test_explain_health_score_factors(self) -> None:
        self.assertEqual(explain_health_score(0, 50.0, 60.0, False), [])
        factors = explain_health_score(600 * 1024 * 1024, 60.0, 84.3, True)
        self.assertEqual(len(factors), 3)
        self.assertIn("-12", factors[0])
        self.assertEqual(factors[1], "RAM (84%): -8")
        self.assertEqual(factors[2], "Reinício pendente: -10")

    def test_registry_contains_all_sixteen_tasks_with_benefits(self) -> None:
        tasks = TaskRegistry.get_tasks()
        self.assertEqual(len(tasks), 18)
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
                "browser_cache",
                "delivery_thumb_cache",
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
                    self.assertEqual(len(state_data["tasks"]), 18)
                    self.assertIn("power_plan", state_data)
                    self.assertFalse(state_data["has_session_scan"])
                    for task_item in state_data["tasks"]:
                        self.assertTrue(task_item["benefit"])

                # Quick preset enables the safe defaults including new browser/thumb modules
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
                            "browser_cache",
                            "delivery_thumb_cache",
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

                req_skip = Request(
                    f"{srv.base_url}/api/skip",
                    data=b"{}",
                    headers={
                        "X-Auth-Token": srv.auth_token,
                        "Content-Type": "application/json",
                    },
                    method="POST",
                )
                with urlopen(req_skip) as resp:
                    skip_data = json.loads(resp.read().decode("utf-8"))
                    self.assertEqual(skip_data, {"skipped": False})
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

    def test_classify_log_level_no_false_positive_headers(self) -> None:
        self.assertEqual(
            classify_log_level("--- [5/6] Relatórios de Erro e Dumps ---"),
            "accent",
        )
        self.assertEqual(
            classify_log_level("--- [13/13] Limpar Erros do Registro (Seguro) ---"),
            "accent",
        )
        self.assertEqual(
            classify_log_level("Nenhum erro órfão encontrado no registro."),
            "success",
        )
        self.assertEqual(
            classify_log_level("Falha ao gerar backup .reg; limpeza abortada por segurança."),
            "error",
        )
        self.assertEqual(
            classify_log_level("Liberados 10 MB (5 arquivos removidos, 0 em uso)."),
            "success",
        )

    def test_run_command_streaming_utf16le_sfc_format(self) -> None:
        child_code = (
            "import sys, time; "
            "p1 = '\\rVerificação 15% concluída.\\rVerificação 100% concluída.\\r\\n'.encode('utf-16-le'); "
            "sys.stdout.buffer.write(p1[:7]); sys.stdout.buffer.flush(); time.sleep(0.05); "
            "sys.stdout.buffer.write(p1[7:]); sys.stdout.buffer.flush()"
        )
        lines: list[str] = []
        rc = run_command_streaming([sys.executable, "-c", child_code], on_log=lines.append)
        self.assertEqual(rc, 0)
        self.assertEqual(
            lines,
            [
                "Verificação 15% concluída.",
                "Verificação 100% concluída.",
            ],
        )
        self.assertEqual([parse_cli_percent(x) for x in lines], [15.0, 100.0])

    def test_run_command_streaming_cancel_clean(self) -> None:
        cancel = threading.Event()
        timer = threading.Timer(0.2, cancel.set)
        timer.start()
        t0 = time.monotonic()
        try:
            run_command_streaming(
                [sys.executable, "-c", "import time; time.sleep(10)"],
                cancel_event=cancel,
            )
        finally:
            timer.cancel()
        elapsed = time.monotonic() - t0
        self.assertTrue(cancel.is_set())
        self.assertLess(elapsed, 4.0)

    def test_controller_state_exposes_active_task_and_progress(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ctrl = OptimizerController(config_store=ConfigStore(Path(tmp) / "cfg.json"))
            st = ctrl.get_state()
            self.assertIn("active_task", st)
            self.assertIsNone(st["active_task"])
            self.assertIn("update", st)
            self.assertEqual(st["update"]["stage"], "idle")
            self.assertTrue(all("progress" in t and t["progress"] is None for t in st["tasks"]))

    def test_run_command_streaming_skip_and_callback_resilience(self) -> None:
        skip = threading.Event()
        timer = threading.Timer(0.2, skip.set)
        timer.start()
        t0 = time.monotonic()
        try:
            run_command_streaming(
                [sys.executable, "-c", "import time; time.sleep(10)"],
                skip_event=skip,
            )
        finally:
            timer.cancel()
        self.assertTrue(skip.is_set())
        self.assertLess(time.monotonic() - t0, 4.0)

        calls = {"n": 0}

        def _flaky_log(_line: str) -> None:
            calls["n"] += 1
            if calls["n"] == 1:
                raise RuntimeError("simulated ui callback error")

        rc = run_command_streaming(
            [sys.executable, "-c", "print('line1'); print('line2'); print('line3')"],
            on_log=_flaky_log,
        )
        self.assertEqual(rc, 0)
        self.assertEqual(calls["n"], 3)

    def test_dism_commands_include_norestart_and_skip_status(self) -> None:
        dism_task = OptimizationTask(
            id="dism_component_cleanup",
            title="DISM Test",
            description="desc",
            benefit="benefit",
            command_hint="DISM",
            category=TaskCategory.SISTEMA,
            default_enabled=True,
            requires_admin=True,
            badge_text="Sistema",
            badge_tone="violet",
        )
        runner = TaskRunner()
        captured_cmds: list[list[str]] = []

        def _fake_stream(
            cmd,
            cancel_event=None,
            on_log=None,
            on_proc_started=None,
            skip_event=None,
            timeout_seconds=None,
            idle_timeout_seconds=None,
        ):
            captured_cmds.append(list(cmd))
            if skip_event is not None:
                skip_event.set()
            return 1

        logged: list[str] = []
        with patch("optimizer.tasks.shutil.which", return_value="C:\\Windows\\System32\\DISM.exe"), patch(
            "optimizer.tasks.run_command_streaming", side_effect=_fake_stream
        ):
            res = runner._execute_single(
                dism_task,
                threading.Event(),
                logged.append,
                skip_event=threading.Event(),
            )
        self.assertTrue(captured_cmds)
        self.assertIn("/NoRestart", captured_cmds[0])
        self.assertEqual(res.status, TaskStatus.CANCELLED)
        self.assertEqual(res.message, "Etapa pulada pelo usuário.")
        self.assertFalse(any("%" in line for line in logged))


class TestUpdater(unittest.TestCase):
    def test_version_parsing_and_comparison(self) -> None:
        self.assertEqual(parse_version("v2.5.0"), (2, 5, 0))
        self.assertEqual(parse_version("2.4"), (2, 4))
        self.assertTrue(is_newer_version("v2.5.0", "2.4.0"))
        self.assertFalse(is_newer_version("v2.4.0", "2.4.0"))
        self.assertFalse(is_newer_version("v2.3.9", "2.4.0"))

    def test_select_release_assets_and_sha256_parsing(self) -> None:
        assets = [
            {"name": "SHA256SUMS.txt", "browser_download_url": "https://example.com/SHA256SUMS.txt"},
            {"name": "Driftweb.Optimizer.exe", "browser_download_url": "https://example.com/Driftweb.Optimizer.exe", "size": 1234},
        ]
        exe_asset, sha_url = select_release_assets(assets)
        self.assertIsNotNone(exe_asset)
        assert exe_asset is not None
        self.assertEqual(exe_asset["name"], "Driftweb.Optimizer.exe")
        self.assertEqual(sha_url, "https://example.com/SHA256SUMS.txt")

        digest = "a" * 64
        sums_txt = f"{digest}  Driftweb Optimizer.exe\n"
        self.assertEqual(parse_expected_sha256(sums_txt, "Driftweb.Optimizer.exe"), digest)

    def test_check_for_update_mocked(self) -> None:
        payload = {
            "tag_name": "v2.6.0",
            "html_url": "https://github.com/endrigocostaluiz/Driftweb-Optimizer/releases/tag/v2.6.0",
            "draft": False,
            "prerelease": False,
            "assets": [
                {
                    "name": "Driftweb.Optimizer.exe",
                    "browser_download_url": "https://github.com/endrigocostaluiz/Driftweb-Optimizer/releases/download/v2.6.0/Driftweb.Optimizer.exe",
                    "size": 4096,
                }
            ],
        }
        with patch("optimizer.updater._http_get_bytes", return_value=json.dumps(payload).encode("utf-8")):
            rel = check_for_update(current_version="2.5.0")
            self.assertIsNotNone(rel)
            assert rel is not None
            self.assertEqual(rel.version, "2.6.0")
            self.assertEqual(rel.asset_name, "Driftweb.Optimizer.exe")
            self.assertIsNone(check_for_update(current_version="2.6.0"))

    def test_download_update_verifies_mz_and_sha256(self) -> None:
        payload_bytes = b"MZ" + b"\x90" * 4094
        good_hash = hashlib.sha256(payload_bytes).hexdigest()
        bad_hash = "0" * 64
        state = {"sha": f"{good_hash}  Driftweb.Optimizer.exe\n"}

        class _Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: object) -> None:
                return

            def do_GET(self) -> None:
                if self.path == "/app.exe":
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(payload_bytes)))
                    self.end_headers()
                    self.wfile.write(payload_bytes)
                elif self.path == "/SHA256SUMS.txt":
                    raw = state["sha"].encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(raw)))
                    self.end_headers()
                    self.wfile.write(raw)
                else:
                    self.send_response(404)
                    self.end_headers()

        srv = HTTPServer(("127.0.0.1", 0), _Handler)
        port = srv.server_address[1]
        thread = threading.Thread(target=srv.serve_forever, daemon=True)
        thread.start()
        try:
            with tempfile.TemporaryDirectory() as tmp:
                dest = Path(tmp) / "Driftweb Optimizer.exe.new"
                rel = ReleaseInfo(
                    version="2.6.0",
                    tag_name="v2.6.0",
                    html_url="https://example.com/rel",
                    asset_name="Driftweb.Optimizer.exe",
                    download_url=f"http://127.0.0.1:{port}/app.exe",
                    asset_size=len(payload_bytes),
                    sha256_url=f"http://127.0.0.1:{port}/SHA256SUMS.txt",
                )
                seen_prog: list[tuple[int, int]] = []
                download_update(rel, dest, on_progress=lambda a, b: seen_prog.append((a, b)))
                self.assertTrue(dest.exists())
                self.assertEqual(dest.read_bytes(), payload_bytes)
                self.assertTrue(seen_prog)

                # Mismatch removes downloaded artifact and raises
                state["sha"] = f"{bad_hash}  Driftweb.Optimizer.exe\n"
                dest_bad = Path(tmp) / "bad.exe.new"
                with self.assertRaises(ValueError):
                    download_update(rel, dest_bad)
                self.assertFalse(dest_bad.exists())
        finally:
            srv.shutdown()
            srv.server_close()

    def test_build_updater_ps1_escapes_quotes_and_supports_rollback(self) -> None:
        script = build_updater_ps1(
            Path(r"C:\O'Reilly Tools\Driftweb Optimizer.exe"),
            Path(r"C:\O'Reilly Tools\Driftweb Optimizer.exe.new"),
            4321,
            parent_pid=9999,
        )
        self.assertIn("O''Reilly Tools", script)
        self.assertIn("$childPid = 4321", script)
        self.assertIn("$parentPid = 9999", script)
        self.assertIn("0x4D", script)
        self.assertIn("0x5A", script)
        self.assertIn("Move-Item -LiteralPath $targetExe -Destination $backupExe", script)
        self.assertIn("Move-Item -LiteralPath $backupExe -Destination $targetExe", script)
        self.assertIn("Start-Process -FilePath $targetExe -ArgumentList '--skip-update'", script)
        self.assertIn("--skip-update", script)

    def test_meipass_protected_from_temp_scan_and_clean(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            temp_root = Path(tmp)
            meipass_dir = temp_root / "_MEI999999"
            meipass_dir.mkdir()
            base_zip = meipass_dir / "base_library.zip"
            base_zip.write_bytes(b"zipdata")
            junk_file = temp_root / "stale_cache.tmp"
            junk_file.write_bytes(b"12345")
            ps_script = temp_root / "driftweb-update-1234.ps1"
            ps_script.write_text("# updater", encoding="utf-8")

            with patch.object(sys, "_MEIPASS", str(meipass_dir), create=True):
                self.assertFalse(is_protected_runtime_path(temp_root))
                self.assertTrue(is_protected_runtime_path(meipass_dir))
                self.assertTrue(is_protected_runtime_path(base_zip))
                self.assertTrue(is_protected_runtime_path(ps_script))

                metrics = scan_directories([temp_root])
                self.assertEqual(metrics.file_count, 1)
                self.assertEqual(metrics.total_bytes, 5)

                freed, deleted, skipped = clean_directory_contents(temp_root)
                self.assertEqual(freed, 5)
                self.assertEqual(deleted, 1)
                self.assertGreaterEqual(skipped, 2)
                self.assertTrue(base_zip.exists())
                self.assertTrue(ps_script.exists())
                self.assertFalse(junk_file.exists())

    def test_run_command_streaming_timeout_and_progress_skip(self) -> None:
        lines: list[str] = []
        rc = run_command_streaming(
            [sys.executable, "-c", "import time; time.sleep(5)"],
            on_log=lines.append,
            timeout_seconds=0.3,
        )
        self.assertEqual(rc, -124)
        self.assertTrue(any("Tempo limite" in line for line in lines))

        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "cache"
            target.mkdir()
            for i in range(5):
                (target / f"f{i}.tmp").write_bytes(b"x")
            skip = threading.Event()
            seen: list[int] = []

            def _on_prog(count: int) -> None:
                seen.append(count)
                skip.set()

            freed, deleted, _ = clean_directory_contents(
                target,
                skip_event=skip,
                on_progress=_on_prog,
                _state={"seen": 0, "last_emit": 0.0},
            )
            self.assertEqual(freed, 1)
            self.assertEqual(deleted, 1)
            self.assertEqual(seen, [1])

        cleaner = RegistryCleaner()
        issue = RegistryIssue(
            root_name="HKEY_CURRENT_USER",
            subkey=r"Software\Microsoft\Windows\CurrentVersion\Run",
            value_name="FakeApp",
            value_data=r"C:\Missing\app.exe",
            value_type=winreg.REG_SZ,
            missing_target=r"C:\Missing\app.exe",
            category_label="Inicialização órfã (Run)",
        )
        with tempfile.TemporaryDirectory() as tmp:
            skip_reg = threading.Event()
            reg_prog: list[float] = []
            with patch("optimizer.registry_cleaner.winreg.OpenKey"), patch(
                "optimizer.registry_cleaner.winreg.DeleteValue"
            ):
                removed, skipped, backup = cleaner.clean(
                    [issue, issue],
                    backup_dir=Path(tmp),
                    skip_event=skip_reg,
                    on_progress=lambda p: (reg_prog.append(p), skip_reg.set()),
                )
            self.assertIsNotNone(backup)
            assert backup is not None
            self.assertTrue(backup.exists())
            self.assertEqual(removed, 1)
            self.assertEqual(skipped, 0)
            self.assertEqual(reg_prog, [50.0])

    def test_manual_update_check_route(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ctrl = OptimizerController(config_store=ConfigStore(Path(tmp) / "cfg.json"))
            srv = OptimizerServer(controller=ctrl, auto_shutdown=False)
            srv.start()
            try:
                with patch("optimizer.controller.check_for_update", return_value=None):
                    req = Request(
                        f"{srv.base_url}/api/update/check",
                        data=b"{}",
                        headers={
                            "X-Auth-Token": srv.auth_token,
                            "Content-Type": "application/json",
                        },
                        method="POST",
                    )
                    with urlopen(req) as resp:
                        self.assertEqual(resp.status, 200)
                        body = json.loads(resp.read().decode("utf-8"))
                        self.assertIn("started", body)

                    deadline = time.monotonic() + 2.0
                    st = ctrl.get_state()
                    while time.monotonic() < deadline:
                        st = ctrl.get_state()
                        if st["update"]["stage"] == "up_to_date":
                            break
                        time.sleep(0.05)

                    self.assertEqual(st["update"]["stage"], "up_to_date")
                    self.assertTrue(st["update"]["manual"])
                    self.assertIn("versão mais recente", st["update"]["message"])
            finally:
                srv.stop()

    def test_refresh_scan_after_run_excludes_locked_files_from_reclaimable(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ctrl = OptimizerController(config_store=ConfigStore(Path(tmp) / "cfg.json"))
            locked_metrics = ScanMetrics(exists=True, total_bytes=600 * 1024 * 1024, file_count=12)
            empty_metrics = ScanMetrics(exists=True, total_bytes=0, file_count=0)

            def _fake_scan(paths):
                joined = "|".join(str(p).lower() for p in paths)
                if "nvidia" in joined:
                    return locked_metrics
                return empty_metrics

            with patch("optimizer.controller.scan_directories", side_effect=_fake_scan), patch(
                "optimizer.controller.TaskRunner.scan_delivery_thumb_cache", return_value=empty_metrics
            ), patch("optimizer.controller.query_recycle_bin", return_value=empty_metrics), patch(
                "optimizer.controller.query_recycle_bin", return_value=empty_metrics
            ), patch("optimizer.controller.RegistryCleaner.scan", return_value=[]), patch(
                "optimizer.system_info.get_disk_info", return_value=(600, 1000, 60.0)
            ), patch(
                "optimizer.system_info.get_ram_info", return_value=(16, 32, 50.0)
            ), patch(
                "optimizer.system_info.has_pending_reboot", return_value=False
            ):
                ctrl._refresh_scan_after_run(
                    [TaskResult(task_id="nvidia_cache", status=TaskStatus.DONE, message="ok")]
                )
                snap = ctrl.get_state()["snapshot"]
                self.assertEqual(snap["total_reclaimable_bytes"], 0)
                self.assertEqual(snap["total_reclaimable_files"], 0)
                self.assertEqual(snap["in_use_bytes"], 600 * 1024 * 1024)
                self.assertEqual(snap["in_use_files"], 12)
                self.assertEqual(snap["health_score"], 100)

    def test_server_does_not_shutdown_while_update_busy(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ctrl = OptimizerController(config_store=ConfigStore(Path(tmp) / "cfg.json"))
            srv = OptimizerServer(controller=ctrl, auto_shutdown=True)
            try:
                ctrl._update_in_progress = True
                srv._grace_check()
                self.assertFalse(srv.shutdown_event.is_set())

                ctrl._update_in_progress = False
                srv._grace_check()
                self.assertTrue(srv.shutdown_event.is_set())
            finally:
                srv.stop()

    def test_sse_disconnect_triggers_auto_shutdown_without_deadlock(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ctrl = OptimizerController(config_store=ConfigStore(Path(tmp) / "cfg.json"))
            srv = OptimizerServer(controller=ctrl, auto_shutdown=True)
            try:
                srv.on_sse_connect()
                srv.on_sse_disconnect()
                self.assertTrue(srv.shutdown_event.wait(timeout=4.0))
            finally:
                srv.stop()


class TestV26PerformanceFeatures(unittest.TestCase):
    def test_browser_cache_and_thumbcache_safety(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            local = Path(tmp) / "local"
            roaming = Path(tmp) / "roaming"
            chrome_def = local / "Google" / "Chrome" / "User Data" / "Default"
            (chrome_def / "Cache" / "Cache_Data").mkdir(parents=True)
            (chrome_def / "Code Cache").mkdir(parents=True)
            (chrome_def / "Cookies").write_bytes(b"keep-me")
            ff_prof = local / "Mozilla" / "Firefox" / "Profiles" / "abc.default-release"
            (ff_prof / "cache2").mkdir(parents=True)

            dirs = _get_browser_cache_dirs(local_app_data=local, roaming_app_data=roaming)
            names = [p.as_posix() for p in dirs]
            self.assertTrue(any(n.endswith("Default/Cache/Cache_Data") for n in names))
            self.assertTrue(any(n.endswith("Default/Code Cache") for n in names))
            self.assertTrue(any(n.endswith("abc.default-release/cache2") for n in names))
            self.assertFalse(any("Cookies" in n for n in names))

            explorer_dir = local / "Microsoft" / "Windows" / "Explorer"
            explorer_dir.mkdir(parents=True)
            (explorer_dir / "thumbcache_256.db").write_bytes(b"a" * 120)
            (explorer_dir / "iconcache_32.db").write_bytes(b"b" * 80)
            (explorer_dir / "keep_settings.dat").write_bytes(b"c" * 50)

            m = scan_thumbcache_files(explorer_dir)
            self.assertEqual(m.file_count, 2)
            self.assertEqual(m.total_bytes, 200)
            freed, deleted, skipped, _ = clean_thumbcache_files(explorer_dir)
            self.assertEqual(freed, 200)
            self.assertEqual(deleted, 2)
            self.assertEqual(skipped, 0)
            self.assertTrue((explorer_dir / "keep_settings.dat").exists())

    def test_top_ram_processes_parsing_ptbr_and_en(self) -> None:
        sample_csv = (
            '"System Idle Process","0","Services","0","8 K"\n'
            '"chrome.exe","100","Console","1","100.000 K"\n'
            '"chrome.exe","101","Console","1","50,000 K"\n'
            '"Code.exe","200","Console","1","120.000 K"\n'
        )
        top = get_top_ram_processes(limit=2, _raw_csv=sample_csv)
        self.assertEqual(len(top), 2)
        self.assertEqual(top[0]["name"], "chrome.exe")
        self.assertEqual(top[0]["count"], 2)
        self.assertEqual(top[0]["bytes"], 150000 * 1024)
        self.assertEqual(top[1]["name"], "Code.exe")

    def test_powercfg_parsing_and_startup_approved_flags(self) -> None:
        raw_plans = (
            "GUID do Esquema de Energia: 381b4222-f694-41f0-9685-ff5bb260df2e  (Equilibrado)\n"
            "GUID do Esquema de Energia: b9ad3620-bab9-4247-8c00-92417ade4636  (Desempenho Máximo) *\n"
        )
        parsed = _parse_powercfg_list(raw_plans)
        self.assertEqual(len(parsed), 2)
        self.assertEqual(parsed[1]["mode"], "ultimate")
        self.assertTrue(parsed[1]["active"])
        info = get_power_plan_info(_raw_list=raw_plans)
        self.assertEqual(info["active_mode"], "ultimate")
        self.assertEqual(info["active_label"], "Desempenho Máximo")

        self.assertTrue(is_startup_approved_enabled(None))
        self.assertTrue(is_startup_approved_enabled(b"\x02" + b"\x00" * 11))
        self.assertFalse(is_startup_approved_enabled(b"\x03" + b"\x00" * 11))
        with self.assertRaises(KeyError):
            set_startup_app_enabled("", True)

    def test_can_self_update_distinguishes_onefile_and_onedir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            exe = root / "Driftweb Optimizer.exe"
            exe.write_bytes(b"MZ")
            with patch.object(sys, "frozen", True, create=True), patch.object(
                sys, "executable", str(exe)
            ):
                self.assertTrue(can_self_update())
                (root / "_internal").mkdir()
                self.assertFalse(can_self_update())

    def test_v26_http_endpoints(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ctrl = OptimizerController(config_store=ConfigStore(Path(tmp) / "cfg.json"))
            srv = OptimizerServer(controller=ctrl, auto_shutdown=False)
            srv.start()
            try:
                for path, key in (
                    ("/api/power", "active_mode"),
                    ("/api/startup", "apps"),
                    ("/api/processes/top", "processes"),
                ):
                    req = Request(
                        f"{srv.base_url}{path}",
                        headers={"X-Auth-Token": srv.auth_token},
                    )
                    with urlopen(req) as resp:
                        self.assertEqual(resp.status, 200)
                        body = json.loads(resp.read().decode("utf-8"))
                        self.assertIn(key, body)
            finally:
                srv.stop()


class TestV262PendingRebootResilience(unittest.TestCase):
    def test_run_command_streaming_idle_timeout(self) -> None:
        logs: list[str] = []
        started = time.monotonic()
        rc = run_command_streaming(
            [sys.executable, "-c", "import time; time.sleep(5)"],
            on_log=logs.append,
            idle_timeout_seconds=0.35,
        )
        elapsed = time.monotonic() - started
        self.assertEqual(rc, -125)
        self.assertLess(elapsed, 3.0)
        self.assertTrue(any("sem resposta" in ln.lower() for ln in logs))

    def test_servicing_task_skips_cleanly_on_pending_reboot_and_continues(self) -> None:
        runner = TaskRunner()
        tasks_map = {t.id: t for t in TaskRegistry.get_tasks()}
        selected = [tasks_map["dism_restore"], tasks_map["flush_dns"]]
        logs: list[str] = []
        finished: list[list[TaskResult]] = []

        def fake_stream(cmd: list[str], **kwargs) -> int:
            on_log = kwargs.get("on_log")
            if cmd[0] == "DISM":
                if on_log:
                    on_log("Reparo de sistema pendente; reinicialização para ser concluído.")
                return 3010
            if on_log:
                on_log("Cache de DNS liberado.")
            return 0

        with patch("optimizer.tasks.has_pending_reboot", return_value=True), patch(
            "optimizer.tasks.shutil.which", return_value="C:\\Windows\\System32\\cmd.exe"
        ), patch("optimizer.tasks.run_command_streaming", side_effect=fake_stream):
            runner.run_selected(
                selected,
                admin_mode=True,
                cancel_event=threading.Event(),
                on_task_start=lambda *_args: None,
                on_task_done=lambda *_args: None,
                on_log=logs.append,
                on_all_done=finished.append,
            )

        self.assertEqual(len(finished), 1)
        results = finished[0]
        self.assertEqual(len(results), 2)
        self.assertEqual(results[0].task_id, "dism_restore")
        self.assertEqual(results[0].status, TaskStatus.SKIPPED)
        self.assertTrue(results[0].requires_reboot)
        self.assertEqual(results[1].task_id, "flush_dns")
        self.assertEqual(results[1].status, TaskStatus.DONE)


class TestPyInstallerEnvSanitization(unittest.TestCase):
    def test_strip_pyinstaller_env_removes_pyi_and_meipass2(self) -> None:
        raw = {
            "PATH": "C:\\Windows\\System32",
            "TEMP": "C:\\Temp",
            "_PYI_PARENT_PROCESS_LEVEL": "1",
            "_PYI_APPLICATION_HOME_DIR": "C:\\Temp\\_MEI123",
            "_PYI_ARCHIVE_FILE": "C:\\Driftweb Optimizer.exe",
            "_PYI_SPLASH_IPC": "1234",
            "_PYI_CUSTOM": "abc",
            "_MEIPASS2": "C:\\Temp\\_MEI123",
        }
        cleaned = strip_pyinstaller_env(raw)
        self.assertEqual(cleaned, {"PATH": "C:\\Windows\\System32", "TEMP": "C:\\Temp"})

    def test_build_updater_ps1_clears_pyi_env_before_relaunch(self) -> None:
        script = build_updater_ps1(
            current_exe=Path("C:\\App\\Driftweb Optimizer.exe"),
            new_exe=Path("C:\\Temp\\Driftweb Optimizer.new.exe"),
            current_pid=4242,
        )
        clear_idx = script.find("Env:_PYI_*")
        meipass_idx = script.find("Env:_MEIPASS2")
        launch_idx = script.find("Start-Process -FilePath $targetExe")
        self.assertGreater(clear_idx, -1)
        self.assertGreater(meipass_idx, clear_idx)
        self.assertGreater(launch_idx, meipass_idx)

    def test_launch_replace_and_restart_passes_sanitized_env(self) -> None:
        captured: dict[str, object] = {}

        def _fake_popen(*args, **kwargs):
            captured["env"] = kwargs.get("env")
            return None

        fake_env = {
            "PATH": os.environ.get("PATH", ""),
            "_PYI_PARENT_PROCESS_LEVEL": "1",
            "_PYI_APPLICATION_HOME_DIR": "C:\\Temp\\_MEI123",
        }
        ps_path: Path | None = None
        try:
            with patch.dict(os.environ, fake_env, clear=True), patch(
                "optimizer.updater.subprocess.Popen", side_effect=_fake_popen
            ):
                ps_path = launch_replace_and_restart(
                    current_exe=Path("C:\\App\\Driftweb Optimizer.exe"),
                    new_exe=Path("C:\\Temp\\Driftweb Optimizer.new.exe"),
                    current_pid=987654,
                )
            env_passed = captured.get("env")
            self.assertIsInstance(env_passed, dict)
            assert isinstance(env_passed, dict)
            self.assertFalse(any(k.startswith("_PYI_") for k in env_passed))
            self.assertNotIn("_MEIPASS2", env_passed)
        finally:
            if ps_path and ps_path.exists():
                ps_path.unlink(missing_ok=True)

    def test_relaunch_as_admin_hides_pyi_env_during_shellexecute(self) -> None:
        seen_during_call: dict[str, str] = {}

        def _fake_shellexecute(*_args):
            seen_during_call.update(os.environ)
            return 42

        fake_env = {
            "PATH": os.environ.get("PATH", ""),
            "_PYI_PARENT_PROCESS_LEVEL": "1",
            "_MEIPASS2": "C:\\Temp\\_MEI999",
        }
        with patch.dict(os.environ, fake_env, clear=True), patch(
            "ctypes.windll.shell32.ShellExecuteW", side_effect=_fake_shellexecute
        ):
            ok = relaunch_as_admin(Path("C:\\App\\Driftweb Optimizer.pyw"), extra_args="--no-elevate")
            self.assertTrue(ok)
            self.assertEqual(os.environ.get("_PYI_PARENT_PROCESS_LEVEL"), "1")
            self.assertEqual(os.environ.get("_MEIPASS2"), "C:\\Temp\\_MEI999")
        self.assertNotIn("_PYI_PARENT_PROCESS_LEVEL", seen_during_call)
        self.assertNotIn("_MEIPASS2", seen_during_call)


class TestSidebarLayoutCss(unittest.TestCase):
    def test_sidebar_scroll_and_fixed_gauge_card(self) -> None:
        css = (Path(__file__).resolve().parent.parent / "optimizer" / "web" / "styles.css").read_text(
            encoding="utf-8"
        )
        self.assertIn(".sidebar > *", css)
        self.assertRegex(css, r"\.sidebar\s*\{[^}]*overflow-y:\s*auto;")
        self.assertRegex(css, r"\.sidebar\s*>\s*\*\s*\{[^}]*flex-shrink:\s*0;")
        self.assertRegex(
            css,
            r"\.gauge-card\s*\{[^}]*flex:\s*0\s+0\s+184px;[^}]*height:\s*184px;[^}]*min-height:\s*184px;",
        )


class TestNativeInstallerSupport(unittest.TestCase):
    def test_config_store_uses_localappdata_when_installed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            app_dir = root / "ProgramFiles"
            local_app = root / "LocalApp"
            app_dir.mkdir()
            fake_exe = app_dir / "Driftweb Optimizer.exe"
            fake_exe.write_bytes(b"MZ")
            (app_dir / "unins000.exe").write_bytes(b"MZ")

            with patch.object(sys, "frozen", True, create=True), patch.object(
                sys, "executable", str(fake_exe)
            ), patch.dict(os.environ, {"LOCALAPPDATA": str(local_app)}):
                store = ConfigStore()
                self.assertEqual(
                    store.path,
                    local_app / "DriftwebOptimizer" / "config.json",
                )

    def test_is_installed_app_detects_unins_exe(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            exe = root / "Driftweb Optimizer.exe"
            exe.write_bytes(b"MZ")
            with patch.object(sys, "frozen", True, create=True), patch.object(
                sys, "executable", str(exe)
            ):
                self.assertFalse(is_installed_app())
                (root / "unins000.exe").write_bytes(b"MZ")
                self.assertTrue(is_installed_app())

    def test_select_assets_distinguishes_setup_from_standalone_and_sha256(self) -> None:
        assets = [
            {
                "name": "Driftweb-Optimizer-Setup.exe",
                "browser_download_url": "https://example.com/Driftweb-Optimizer-Setup.exe",
                "size": 12000,
            },
            {
                "name": "Driftweb-Optimizer-Portable.zip",
                "browser_download_url": "https://example.com/Driftweb-Optimizer-Portable.zip",
                "size": 9500,
            },
            {
                "name": "Driftweb.Optimizer.exe",
                "browser_download_url": "https://example.com/Driftweb.Optimizer.exe",
                "size": 9300,
            },
            {
                "name": "SHA256SUMS.txt",
                "browser_download_url": "https://example.com/SHA256SUMS.txt",
                "size": 256,
            },
        ]
        exe_asset, sha_url = select_release_assets(assets)
        inst_asset = select_installer_asset(assets)
        self.assertIsNotNone(exe_asset)
        self.assertIsNotNone(inst_asset)
        assert exe_asset is not None and inst_asset is not None
        self.assertEqual(exe_asset["name"], "Driftweb.Optimizer.exe")
        self.assertEqual(inst_asset["name"], "Driftweb-Optimizer-Setup.exe")
        self.assertEqual(sha_url, "https://example.com/SHA256SUMS.txt")

        setup_hash = "1" * 64
        standalone_hash = "2" * 64
        sums = (
            f"{setup_hash}  Driftweb-Optimizer-Setup.exe\n"
            f"{standalone_hash}  Driftweb Optimizer.exe\n"
        )
        self.assertEqual(parse_expected_sha256(sums, "Driftweb-Optimizer-Setup.exe"), setup_hash)
        self.assertEqual(parse_expected_sha256(sums, "Driftweb.Optimizer.exe"), standalone_hash)

    def test_download_and_launch_installer_update(self) -> None:
        payload = b"MZ" + b"\x00" * 2046
        digest = hashlib.sha256(payload).hexdigest()
        sums = f"{digest}  Driftweb-Optimizer-Setup.exe\n".encode("utf-8")

        class _Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: object) -> None:
                return

            def do_GET(self) -> None:
                if self.path == "/setup.exe":
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(payload)))
                    self.end_headers()
                    self.wfile.write(payload)
                elif self.path == "/SHA256SUMS.txt":
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(sums)))
                    self.end_headers()
                    self.wfile.write(sums)
                else:
                    self.send_response(404)
                    self.end_headers()

        srv = HTTPServer(("127.0.0.1", 0), _Handler)
        port = srv.server_address[1]
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            with tempfile.TemporaryDirectory() as tmp:
                dest = Path(tmp) / "Driftweb-Optimizer-Setup-2.7.0.exe"
                rel = ReleaseInfo(
                    version="2.7.0",
                    tag_name="v2.7.0",
                    html_url="https://example.com/rel",
                    asset_name="Driftweb.Optimizer.exe",
                    download_url=f"http://127.0.0.1:{port}/other.exe",
                    asset_size=len(payload),
                    sha256_url=f"http://127.0.0.1:{port}/SHA256SUMS.txt",
                    installer_asset_name="Driftweb-Optimizer-Setup.exe",
                    installer_download_url=f"http://127.0.0.1:{port}/setup.exe",
                    installer_asset_size=len(payload),
                )
                download_installer_update(rel, dest)
                self.assertTrue(dest.exists())
                self.assertEqual(dest.read_bytes(), payload)

                captured: dict[str, object] = {}

                def _fake_popen(cmd, **kwargs):
                    captured["cmd"] = cmd
                    captured["env"] = kwargs.get("env")
                    return None

                with patch.dict(
                    os.environ,
                    {"PATH": "C:\\Windows\\System32", "_PYI_PARENT_PROCESS_LEVEL": "1", "_MEIPASS2": "X"},
                    clear=True,
                ), patch("optimizer.updater.subprocess.Popen", side_effect=_fake_popen):
                    launch_installer_update(dest, silent=True)

                cmd = captured["cmd"]
                assert isinstance(cmd, list)
                self.assertEqual(cmd[0], str(dest))
                for flag in ("/SP-", "/SILENT", "/CLOSEAPPLICATIONS", "/NORESTART"):
                    self.assertIn(flag, cmd)
                self.assertFalse(any("powershell" in str(part).lower() for part in cmd))
                env_passed = captured["env"]
                assert isinstance(env_passed, dict)
                self.assertNotIn("_PYI_PARENT_PROCESS_LEVEL", env_passed)
                self.assertNotIn("_MEIPASS2", env_passed)
        finally:
            srv.shutdown()
            srv.server_close()

    def test_http_update_install_route_and_iss_script(self) -> None:
        iss_path = Path(__file__).resolve().parent.parent / "scripts" / "installer.iss"
        self.assertTrue(iss_path.exists())
        iss_text = iss_path.read_text(encoding="utf-8")
        self.assertIn("OutputBaseFilename=Driftweb-Optimizer-Setup", iss_text)
        self.assertIn("CloseApplications=yes", iss_text)
        self.assertIn("--skip-update", iss_text)

        with tempfile.TemporaryDirectory() as tmp:
            ctrl = OptimizerController(config_store=ConfigStore(Path(tmp) / "cfg.json"))
            srv = OptimizerServer(controller=ctrl, auto_shutdown=False)
            srv.start()
            try:
                req = Request(
                    f"{srv.base_url}/api/update/install",
                    data=b"{}",
                    headers={
                        "X-Auth-Token": srv.auth_token,
                        "Content-Type": "application/json",
                    },
                    method="POST",
                )
                with urlopen(req) as resp:
                    self.assertEqual(resp.status, 200)
                    body = json.loads(resp.read().decode("utf-8"))
                    self.assertEqual(body, {"started": False, "reason": "not_installed"})
            finally:
                srv.stop()


if __name__ == "__main__":
    unittest.main()
