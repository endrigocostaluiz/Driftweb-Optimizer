"""Task registry, Windows CLI output decoding, safe cleaning, and async execution."""

from __future__ import annotations

import ctypes
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading
import time
from typing import Callable
import winreg

from . import tweaks
from .driver_store import list_obsolete_drivers, measure_obsolete_drivers
from .models import OptimizationTask, ScanMetrics, TaskCategory, TaskResult, TaskStatus
from .registry_cleaner import RegistryCleaner
from .system_info import (
    empty_recycle_bin,
    format_bytes,
    has_pending_reboot,
    is_protected_runtime_path,
    is_reparse_point,
    query_recycle_bin,
    scan_directories,
)

LogCallback = Callable[[str], None]


def decode_windows_output(raw: bytes) -> str:
    """Decode Windows tool output handling UTF-16LE (sfc), UTF-8, OEM CP (850), and CP1252."""
    if not raw:
        return ""

    # sfc /scannow emits UTF-16LE with BOM or alternating null bytes
    if raw.startswith(b"\xff\xfe") or (len(raw) >= 4 and raw[1::2].count(0) > len(raw) // 6):
        try:
            return raw.decode("utf-16-le").lstrip("\ufeff")
        except UnicodeDecodeError:
            pass

    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        pass

    oem_cp = "cp850"
    try:
        cp_num = int(ctypes.windll.kernel32.GetOEMCP())
        if cp_num > 0:
            oem_cp = f"cp{cp_num}"
    except (AttributeError, OSError, ValueError):
        pass

    for enc in (oem_cp, "cp850", "cp1252"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue

    return raw.decode("cp1252", errors="replace")


def _get_local_app_data() -> Path:
    return Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))


def _get_roaming_app_data() -> Path:
    return Path(os.environ.get("APPDATA") or (Path.home() / "AppData" / "Roaming"))


def _get_system_root() -> Path:
    return Path(os.environ.get("SystemRoot") or os.environ.get("WINDIR") or r"C:\Windows")


def _chromium_cache_dirs(profile_dir: Path) -> list[Path]:
    """Cache folders of one Chromium/Electron profile; cookies and logins stay untouched."""
    targets: list[Path] = []
    cache_data = profile_dir / "Cache" / "Cache_Data"
    if cache_data.is_dir():
        targets.append(cache_data)
    elif (profile_dir / "Cache").is_dir():
        targets.append(profile_dir / "Cache")
    for extra in ("Code Cache", "GPUCache"):
        if (profile_dir / extra).is_dir():
            targets.append(profile_dir / extra)
    return targets


def _get_app_cache_dirs() -> list[Path]:
    """Caches of everyday desktop apps (chat, music, game launchers, editors)."""
    local = _get_local_app_data()
    roaming = _get_roaming_app_data()
    teams_web = local / "Packages" / "MSTeams_8wekyb3d8bbwe" / "LocalCache" / "Microsoft" / "MSTeams" / "EBWebView"
    steam_web = local / "Steam" / "htmlcache"
    profiles = [
        roaming / "discord",
        roaming / "discordptb",
        roaming / "discordcanary",
        roaming / "Slack",
        roaming / "Code",
        roaming / "Microsoft" / "Teams",
        teams_web / "Default",
        teams_web / "WV2Profile_tfw",
        local / "Spotify" / "Browser",
        steam_web,
        steam_web / "Default",
    ]
    targets: list[Path] = []
    for profile in profiles:
        targets.extend(_chromium_cache_dirs(profile))
    if (roaming / "Code" / "CachedData").is_dir():
        targets.append(roaming / "Code" / "CachedData")
    return targets


def _get_windows_old_dirs() -> list[Path]:
    return [Path(os.environ.get("SystemDrive", "C:") + "\\") / "Windows.old"]


def _get_npm_cache_dirs() -> list[Path]:
    return [
        _get_local_app_data() / "npm-cache" / "_cacache",
        _get_roaming_app_data() / "npm-cache" / "_cacache",
    ]


def _get_pip_cache_dirs() -> list[Path]:
    return [_get_local_app_data() / "pip" / "cache"]


def _get_nuget_cache_dirs() -> list[Path]:
    local = _get_local_app_data()
    return [
        Path.home() / ".nuget" / "packages",
        local / "NuGet" / "v3-cache",
        local / "NuGet" / "plugins-cache",
    ]


def _get_gradle_cache_dirs() -> list[Path]:
    return [Path.home() / ".gradle" / "caches"]


_SPECIAL_MEASURES: dict[str, Callable[[], ScanMetrics]] = {
    "reduce_hibernation": tweaks.measure_hibernation,
    "windows_suggestions": tweaks.measure_suggestions,
    "old_drivers": measure_obsolete_drivers,
}


def measure_special(task_id: str) -> ScanMetrics | None:
    """Measurement for modules that are not a plain set of folders."""
    measure = _SPECIAL_MEASURES.get(task_id)
    return measure() if measure else None


def _get_browser_cache_dirs(
    local_app_data: Path | None = None,
    roaming_app_data: Path | None = None,
) -> list[Path]:
    """Return ONLY safe cache folders of major browsers (never cookies, logins, or history)."""
    local = local_app_data or _get_local_app_data()
    roaming = roaming_app_data or _get_roaming_app_data()
    targets: list[Path] = []

    chromium_roots = (
        local / "Google" / "Chrome" / "User Data",
        local / "Microsoft" / "Edge" / "User Data",
        local / "BraveSoftware" / "Brave-Browser" / "User Data",
        local / "Opera Software" / "Opera Stable",
        local / "Opera Software" / "Opera GX Stable",
        roaming / "Opera Software" / "Opera Stable",
        roaming / "Opera Software" / "Opera GX Stable",
    )

    def _collect_chromium_profile(profile_dir: Path) -> None:
        if "driftweboptimizer" in str(profile_dir).lower():
            return
        targets.extend(_chromium_cache_dirs(profile_dir))

    for root in chromium_roots:
        if not root.exists() or not root.is_dir():
            continue
        _collect_chromium_profile(root)
        try:
            for entry in os.scandir(root):
                if entry.is_dir(follow_symlinks=False) and (
                    entry.name == "Default" or entry.name.startswith("Profile ")
                ):
                    _collect_chromium_profile(Path(entry.path))
        except OSError:
            continue

    firefox_profiles = local / "Mozilla" / "Firefox" / "Profiles"
    if firefox_profiles.exists() and firefox_profiles.is_dir():
        try:
            for entry in os.scandir(firefox_profiles):
                if entry.is_dir(follow_symlinks=False):
                    cache2 = Path(entry.path) / "cache2"
                    if cache2.is_dir():
                        targets.append(cache2)
        except OSError:
            pass

    return targets


def _get_delivery_opt_dirs() -> list[Path]:
    sys_root = _get_system_root()
    return [
        sys_root / "SoftwareDistribution" / "DeliveryOptimization" / "Cache",
        sys_root
        / "ServiceProfiles"
        / "NetworkService"
        / "AppData"
        / "Local"
        / "Microsoft"
        / "Windows"
        / "DeliveryOptimization"
        / "Cache",
    ]


def _is_thumbcache_filename(name: str) -> bool:
    lower = name.lower()
    return lower.endswith(".db") and (
        lower.startswith("thumbcache_") or lower.startswith("iconcache_")
    )


def scan_thumbcache_files(
    explorer_dir: Path | None = None,
    cancel_event: threading.Event | None = None,
) -> ScanMetrics:
    """Measure only thumbcache_*.db / iconcache_*.db files in Windows Explorer cache."""
    target_dir = explorer_dir or (_get_local_app_data() / "Microsoft" / "Windows" / "Explorer")
    metrics = ScanMetrics()
    if not target_dir.exists() or not target_dir.is_dir() or is_reparse_point(target_dir):
        return metrics
    metrics.exists = True
    try:
        with os.scandir(target_dir) as entries:
            for entry in entries:
                if cancel_event and cancel_event.is_set():
                    break
                if not _is_thumbcache_filename(entry.name):
                    continue
                entry_path = Path(entry.path)
                try:
                    if entry.is_symlink() or is_reparse_point(entry_path):
                        continue
                    if entry.is_file(follow_symlinks=False):
                        metrics.total_bytes += int(entry.stat(follow_symlinks=False).st_size)
                        metrics.file_count += 1
                except OSError:
                    metrics.inaccessible_count += 1
    except OSError:
        metrics.inaccessible_count += 1
    return metrics


def clean_thumbcache_files(
    explorer_dir: Path | None = None,
    cancel_event: threading.Event | None = None,
    skip_event: threading.Event | None = None,
) -> tuple[int, int, int, int]:
    """Remove only thumbcache_*.db and iconcache_*.db inside Explorer cache directory."""
    target_dir = explorer_dir or (_get_local_app_data() / "Microsoft" / "Windows" / "Explorer")
    if not target_dir.exists() or not target_dir.is_dir() or is_reparse_point(target_dir):
        return 0, 0, 0, 0
    freed = 0
    deleted = 0
    skipped = 0
    skipped_bytes = 0
    try:
        entries = list(os.scandir(target_dir))
    except OSError:
        return 0, 0, 1, 0

    for entry in entries:
        if (cancel_event and cancel_event.is_set()) or (skip_event and skip_event.is_set()):
            break
        if not _is_thumbcache_filename(entry.name):
            continue
        entry_path = Path(entry.path)
        try:
            if entry.is_symlink() or is_reparse_point(entry_path) or not entry.is_file(follow_symlinks=False):
                continue
            size = int(entry.stat(follow_symlinks=False).st_size)
            try:
                os.chmod(entry_path, 0o666)
            except OSError:
                pass
            try:
                entry_path.unlink()
                freed += size
                deleted += 1
            except OSError:
                skipped += 1
                skipped_bytes += size
        except OSError:
            skipped += 1
    return freed, deleted, skipped, skipped_bytes


def _get_nvidia_cache_dirs() -> list[Path]:
    base = _get_local_app_data() / "NVIDIA"
    return [base / "DXCache", base / "GLCache"]


def _get_directx_cache_dirs() -> list[Path]:
    local = _get_local_app_data()
    return [
        local / "D3DSCache",
        local / "AMD" / "DxCache",
        local / "AMD" / "GLCache",
    ]


def _get_windows_temp_dirs() -> list[Path]:
    return [_get_system_root() / "Temp"]


def _get_user_temp_dirs() -> list[Path]:
    temp_dir = os.environ.get("TEMP") or os.environ.get("TMP") or tempfile.gettempdir()
    return [Path(temp_dir)]


def _get_crash_report_dirs() -> list[Path]:
    local = _get_local_app_data()
    prog_data = Path(os.environ.get("ProgramData") or r"C:\ProgramData")
    return [
        local / "CrashDumps",
        prog_data / "Microsoft" / "Windows" / "WER" / "ReportArchive",
        prog_data / "Microsoft" / "Windows" / "WER" / "ReportQueue",
    ]


def _get_windows_update_cache_dirs() -> list[Path]:
    return [_get_system_root() / "SoftwareDistribution" / "Download"]


class TaskRegistry:
    """Provides all optimization & cleanup modules and their target paths."""

    @staticmethod
    def get_tasks() -> list[OptimizationTask]:
        return [
            # ---------------- Limpeza ----------------
            OptimizationTask(
                id="nvidia_cache",
                title="Cache de Shaders NVIDIA",
                description="Remove shaders compilados antigos das pastas DXCache e GLCache da NVIDIA.",
                benefit="Evita travamentos (stuttering) em jogos após atualizar driver e libera espaço.",
                command_hint=r"%LOCALAPPDATA%\NVIDIA\DXCache e GLCache",
                category=TaskCategory.LIMPEZA,
                default_enabled=True,
                requires_admin=False,
                badge_text="Seguro",
                badge_tone="accent",
                is_analyzable=True,
            ),
            OptimizationTask(
                id="directx_cache",
                title="Cache de Shaders DirectX e AMD",
                description="Limpa caches gráficos D3DSCache do Windows e shaders compilados AMD.",
                benefit="Reduz engasgos gráficos e remove arquivos antigos de renderização.",
                command_hint=r"%LOCALAPPDATA%\D3DSCache e AMD\DxCache",
                category=TaskCategory.LIMPEZA,
                default_enabled=True,
                requires_admin=False,
                badge_text="Seguro",
                badge_tone="accent",
                is_analyzable=True,
            ),
            OptimizationTask(
                id="user_temp",
                title="Temporários do Usuário",
                description="Apaga restos de instaladores e arquivos temporários da pasta %TEMP%.",
                benefit="Recupera gigabytes ocupados sem risco aos seus arquivos pessoais.",
                command_hint="%TEMP%",
                category=TaskCategory.LIMPEZA,
                default_enabled=True,
                requires_admin=False,
                badge_text="Seguro",
                badge_tone="accent",
                is_analyzable=True,
            ),
            OptimizationTask(
                id="windows_temp",
                title="Temporários do Windows",
                description="Remove arquivos temporários acumulados pelo sistema em C:\\Windows\\Temp.",
                benefit="Libera espaço extra no disco principal e mantém o sistema enxuto.",
                command_hint=r"%SYSTEMROOT%\Temp",
                category=TaskCategory.LIMPEZA,
                default_enabled=True,
                requires_admin=True,
                badge_text="Seguro",
                badge_tone="accent",
                is_analyzable=True,
            ),
            OptimizationTask(
                id="crash_reports",
                title="Relatórios de Erro e Dumps",
                description="Exclui dumps de memória e relatórios antigos do Windows Error Reporting.",
                benefit="Elimina arquivos pesados gerados por travamentos antigos de aplicativos.",
                command_hint=r"%LOCALAPPDATA%\CrashDumps e WER",
                category=TaskCategory.LIMPEZA,
                default_enabled=True,
                requires_admin=False,
                badge_text="Seguro",
                badge_tone="accent",
                is_analyzable=True,
            ),
            OptimizationTask(
                id="windows_update_cache",
                title="Cache do Windows Update",
                description="Limpa pacotes já baixados em SoftwareDistribution\\Download.",
                benefit="Recupera vários GB no disco C: e destrava atualizações pendentes.",
                command_hint=r"%SYSTEMROOT%\SoftwareDistribution\Download",
                category=TaskCategory.LIMPEZA,
                default_enabled=False,
                requires_admin=True,
                badge_text="Libera espaço",
                badge_tone="info",
                is_analyzable=True,
            ),
            OptimizationTask(
                id="recycle_bin",
                title="Esvaziar Lixeira",
                description="Remove permanentemente todos os arquivos descartados na Lixeira do Windows.",
                benefit="Devolve espaço real ao disco imediatamente com um único clique.",
                command_hint="Lixeira do Windows",
                category=TaskCategory.LIMPEZA,
                default_enabled=False,
                requires_admin=False,
                badge_text="Permanente",
                badge_tone="warning",
                is_analyzable=True,
                is_disruptive=True,
            ),
            OptimizationTask(
                id="browser_cache",
                title="Cache de Navegadores",
                description="Limpa apenas arquivos temporários de cache de Chrome, Edge, Brave, Opera e Firefox (sem senhas ou cookies).",
                benefit="Libera centenas de MB a vários GB e acelera o carregamento de páginas sem apagar logins.",
                command_hint="Chrome / Edge / Brave / Firefox (somente Cache)",
                category=TaskCategory.LIMPEZA,
                default_enabled=True,
                requires_admin=False,
                badge_text="Seguro",
                badge_tone="accent",
                is_analyzable=True,
            ),
            OptimizationTask(
                id="delivery_thumb_cache",
                title="Otimização de Entrega e Miniaturas",
                description="Remove caches antigos de atualizações P2P (Delivery Optimization) e miniaturas (thumbcache_*.db) do Explorer.",
                benefit="Recupera vários GB extras no disco C: e corrige ícones ou pré-visualizações travadas.",
                command_hint="DeliveryOptimization\\Cache + Explorer thumbcache",
                category=TaskCategory.LIMPEZA,
                default_enabled=True,
                requires_admin=False,
                badge_text="Seguro",
                badge_tone="accent",
                is_analyzable=True,
            ),
            OptimizationTask(
                id="app_cache",
                title="Cache de Aplicativos",
                description="Limpa o cache de Discord, Teams, Slack, Spotify, Steam e VS Code. Feche esses programas para limpar mais.",
                benefit="Libera espaço sem apagar logins, conversas ou músicas baixadas.",
                command_hint="Pastas Cache / Code Cache / GPUCache dos aplicativos",
                category=TaskCategory.LIMPEZA,
                default_enabled=True,
                requires_admin=False,
                badge_text="Seguro",
                badge_tone="accent",
                is_analyzable=True,
            ),
            OptimizationTask(
                id="windows_old",
                title="Instalação Antiga do Windows",
                description="Remove a pasta Windows.old usando a Limpeza de Disco do próprio Windows, que mostra a janela de progresso dela. Depois disso não é possível voltar à versão anterior.",
                benefit="Costuma liberar vários GB deixados por uma atualização grande.",
                command_hint="cleanmgr (Instalações anteriores do Windows)",
                category=TaskCategory.LIMPEZA,
                default_enabled=False,
                requires_admin=True,
                badge_text="Permanente",
                badge_tone="warning",
                is_analyzable=True,
                is_disruptive=True,
                opt_in=True,
            ),
            OptimizationTask(
                id="reduce_hibernation",
                title="Reduzir Arquivo de Hibernação",
                description="Encolhe o hiberfil.sys. A Inicialização Rápida continua; a opção Hibernar do menu deixa de funcionar. Pode ser desfeito.",
                benefit="Devolve alguns GB no disco C:, conforme a quantidade de RAM.",
                command_hint="powercfg /h /type reduced",
                category=TaskCategory.LIMPEZA,
                default_enabled=False,
                requires_admin=True,
                badge_text="Sem “Hibernar”",
                badge_tone="warning",
                is_analyzable=True,
                is_disruptive=True,
                opt_in=True,
                revertible=True,
            ),
            OptimizationTask(
                id="old_drivers",
                title="Drivers Antigos",
                description="Remove versões de drivers que já têm uma mais nova instalada. O Windows recusa a remoção do que estiver em uso, mas você perde a opção de reverter para a versão anterior.",
                benefit="Recupera espaço ocupado por versões velhas, principalmente de vídeo.",
                command_hint="pnputil /delete-driver oemNN.inf",
                category=TaskCategory.LIMPEZA,
                default_enabled=False,
                requires_admin=True,
                badge_text="Risco médio",
                badge_tone="warning",
                is_analyzable=True,
                is_disruptive=True,
                opt_in=True,
            ),
            # ---------------- Rede (4) ----------------
            OptimizationTask(
                id="flush_dns",
                title="Limpar Cache DNS",
                description="Descarta entradas antigas de endereços web armazenadas no Windows.",
                benefit="Corrige sites que não carregam ou apontam para servidores desatualizados.",
                command_hint="ipconfig /flushdns",
                category=TaskCategory.REDE,
                default_enabled=True,
                requires_admin=False,
                badge_text="Seguro",
                badge_tone="accent",
                is_analyzable=False,
            ),
            OptimizationTask(
                id="arp_cache",
                title="Limpar Cache ARP de Rede",
                description="Remove a tabela local que associa endereços IP a MACs da rede.",
                benefit="Resolve conflitos de IP na rede local e melhora o roteamento no Wi-Fi/cabo.",
                command_hint="netsh interface ip delete arpcache",
                category=TaskCategory.REDE,
                default_enabled=False,
                requires_admin=True,
                badge_text="Rápido",
                badge_tone="info",
                is_analyzable=False,
            ),
            OptimizationTask(
                id="renew_ip",
                title="Renovar Endereço IP",
                description="Libera o IP atual e solicita um novo endereço ao roteador/DHCP.",
                benefit="Restabelece conexão instável, quedas rápidas ou conflito de IP.",
                command_hint="ipconfig /release -> ipconfig /renew",
                category=TaskCategory.REDE,
                default_enabled=False,
                requires_admin=True,
                badge_text="Reinicia rede",
                badge_tone="warning",
                is_analyzable=False,
                is_disruptive=True,
            ),
            OptimizationTask(
                id="winsock_reset",
                title="Resetar Catálogo Winsock",
                description="Restaura a pilha de sockets e rede do Windows para o padrão de fábrica.",
                benefit="Resolve falhas profundas de conexão causadas por VPNs ou proxies antigos.",
                command_hint="netsh winsock reset",
                category=TaskCategory.REDE,
                default_enabled=False,
                requires_admin=True,
                badge_text="Requer reinício",
                badge_tone="warning",
                is_analyzable=False,
                requires_reboot=True,
                is_disruptive=True,
            ),
            # ---------------- Sistema e Disco (4) ----------------
            OptimizationTask(
                id="dism_component_cleanup",
                title="Limpar Componentes Antigos (WinSxS)",
                description="Remove versões obsoletas de atualizações acumuladas na pasta WinSxS.",
                benefit="Reduz o tamanho do Windows em C: sem afetar atualizações instaladas.",
                command_hint="DISM /online /cleanup-image /startcomponentcleanup",
                category=TaskCategory.SISTEMA,
                default_enabled=False,
                requires_admin=True,
                badge_text="Espaço em C:",
                badge_tone="info",
                is_analyzable=False,
                is_disruptive=True,
            ),
            OptimizationTask(
                id="dism_restore",
                title="Reparar Imagem do Windows (DISM)",
                description="Verifica e baixa arquivos íntegros para corrigir a imagem do sistema.",
                benefit="Corrige erros ocultos do Windows Update e falhas estruturais do sistema.",
                command_hint="DISM /online /cleanup-image /restorehealth",
                category=TaskCategory.SISTEMA,
                default_enabled=False,
                requires_admin=True,
                badge_text="Demorado",
                badge_tone="info",
                is_analyzable=False,
                is_disruptive=True,
            ),
            OptimizationTask(
                id="sfc_scan",
                title="Verificar Arquivos do Sistema (SFC)",
                description="Escaneia e substitui arquivos protegidos do Windows corrompidos.",
                benefit="Previne telas azuis, travamentos e erros em recursos nativos.",
                command_hint="sfc /scannow",
                category=TaskCategory.SISTEMA,
                default_enabled=False,
                requires_admin=True,
                badge_text="Demorado",
                badge_tone="info",
                is_analyzable=False,
                is_disruptive=True,
            ),
            OptimizationTask(
                id="defrag_optimize",
                title="Otimizar Unidades de Disco",
                description="Executa TRIM automático em SSDs e desfragmentação inteligente em HDs.",
                benefit="Mantém leitura/gravação rápida e prolonga a saúde do armazenamento.",
                command_hint="defrag /C /O",
                category=TaskCategory.SISTEMA,
                default_enabled=False,
                requires_admin=True,
                badge_text="Demorado",
                badge_tone="info",
                is_analyzable=False,
                is_disruptive=True,
            ),
            OptimizationTask(
                id="registry_cleanup",
                title="Limpar Erros do Registro (Seguro)",
                description="Remove entradas órfãs de programas desinstalados (Inicialização, Compatibilidade e MuiCache) com backup .reg automático.",
                benefit="Elimina buscas por programas inexistentes no login e no Explorer, com backup pronto para restaurar.",
                command_hint="HKCU (Run, AppCompat, MuiCache) + Backup .reg",
                category=TaskCategory.SISTEMA,
                default_enabled=False,
                requires_admin=False,
                badge_text="Com backup .reg",
                badge_tone="accent",
                is_analyzable=True,
                is_disruptive=True,
            ),
            OptimizationTask(
                id="windows_suggestions",
                title="Desligar Sugestões e Anúncios",
                description="Desativa sugestões do Iniciar, dicas, propaganda nas Configurações e no Explorador e o ID de anúncios, só para o seu usuário. Pode ser desfeito.",
                benefit="Menos propaganda no Windows. Não altera o desempenho.",
                command_hint="HKCU (ContentDeliveryManager, Explorer, AdvertisingInfo)",
                category=TaskCategory.SISTEMA,
                default_enabled=False,
                requires_admin=False,
                badge_text="Reversível",
                badge_tone="accent",
                is_analyzable=True,
                opt_in=True,
                revertible=True,
            ),
            # ---------------- Desenvolvedor (4) ----------------
            OptimizationTask(
                id="npm_cache",
                title="Cache do npm",
                description="Apaga pacotes baixados pelo npm. O próximo npm install baixa o que precisar de novo.",
                benefit="Recupera espaço acumulado por projetos Node.",
                command_hint=r"%LOCALAPPDATA%\npm-cache\_cacache",
                category=TaskCategory.DESENVOLVEDOR,
                default_enabled=False,
                requires_admin=False,
                badge_text="Baixa de novo",
                badge_tone="info",
                is_analyzable=True,
                opt_in=True,
            ),
            OptimizationTask(
                id="pip_cache",
                title="Cache do pip",
                description="Apaga pacotes e wheels guardados pelo pip. Ambientes já criados continuam funcionando.",
                benefit="Recupera espaço acumulado por projetos Python.",
                command_hint=r"%LOCALAPPDATA%\pip\cache",
                category=TaskCategory.DESENVOLVEDOR,
                default_enabled=False,
                requires_admin=False,
                badge_text="Baixa de novo",
                badge_tone="info",
                is_analyzable=True,
                opt_in=True,
            ),
            OptimizationTask(
                id="nuget_cache",
                title="Pacotes do NuGet",
                description="Apaga os pacotes .NET baixados. Feche o Visual Studio antes; os projetos precisam restaurar no próximo build.",
                benefit="Recupera espaço acumulado por projetos .NET.",
                command_hint=r"%USERPROFILE%\.nuget\packages",
                category=TaskCategory.DESENVOLVEDOR,
                default_enabled=False,
                requires_admin=False,
                badge_text="Feche a IDE",
                badge_tone="warning",
                is_analyzable=True,
                opt_in=True,
            ),
            OptimizationTask(
                id="gradle_cache",
                title="Cache do Gradle",
                description="Apaga dependências e artefatos guardados pelo Gradle. Feche o Android Studio antes; o próximo build será bem mais lento.",
                benefit="Recupera espaço acumulado por projetos Java e Android.",
                command_hint=r"%USERPROFILE%\.gradle\caches",
                category=TaskCategory.DESENVOLVEDOR,
                default_enabled=False,
                requires_admin=False,
                badge_text="Feche a IDE",
                badge_tone="warning",
                is_analyzable=True,
                opt_in=True,
            ),
        ]

    @staticmethod
    def get_target_paths(task_id: str) -> list[Path]:
        mapping = {
            "nvidia_cache": _get_nvidia_cache_dirs,
            "directx_cache": _get_directx_cache_dirs,
            "windows_temp": _get_windows_temp_dirs,
            "user_temp": _get_user_temp_dirs,
            "crash_reports": _get_crash_report_dirs,
            "windows_update_cache": _get_windows_update_cache_dirs,
            "browser_cache": _get_browser_cache_dirs,
            "delivery_thumb_cache": _get_delivery_opt_dirs,
            "app_cache": _get_app_cache_dirs,
            "windows_old": _get_windows_old_dirs,
            "npm_cache": _get_npm_cache_dirs,
            "pip_cache": _get_pip_cache_dirs,
            "nuget_cache": _get_nuget_cache_dirs,
            "gradle_cache": _get_gradle_cache_dirs,
        }
        factory = mapping.get(task_id)
        return factory() if factory else []


def clean_directory_contents(
    root_dir: Path,
    cancel_event: threading.Event | None = None,
    on_log: LogCallback | None = None,
    skip_event: threading.Event | None = None,
    on_progress: Callable[[int], None] | None = None,
    _state: dict[str, float | int] | None = None,
) -> tuple[int, int, int]:
    """Delete files and child directories inside root_dir without deleting root_dir itself."""
    try:
        unreadable = (
            not root_dir.exists()
            or not root_dir.is_dir()
            or is_reparse_point(root_dir)
            or is_protected_runtime_path(root_dir)
        )
    except OSError:
        return 0, 0, 1
    if unreadable:
        return 0, 0, 0

    freed_bytes = 0
    deleted_files = 0
    skipped_files = 0
    progress_state = _state if _state is not None else {"seen": 0, "last_emit": time.monotonic()}

    try:
        entries = list(os.scandir(root_dir))
    except OSError:
        return 0, 0, 1

    for entry in entries:
        if (cancel_event and cancel_event.is_set()) or (skip_event and skip_event.is_set()):
            break

        entry_path = Path(entry.path)
        try:
            if (
                entry.is_symlink()
                or is_reparse_point(entry_path)
                or is_protected_runtime_path(entry_path)
            ):
                skipped_files += 1
                continue

            if entry.is_dir(follow_symlinks=False):
                sub_freed, sub_del, sub_skip = clean_directory_contents(
                    entry_path,
                    cancel_event=cancel_event,
                    on_log=on_log,
                    skip_event=skip_event,
                    on_progress=on_progress,
                    _state=progress_state,
                )
                freed_bytes += sub_freed
                deleted_files += sub_del
                skipped_files += sub_skip
                try:
                    entry_path.rmdir()
                except OSError:
                    pass
            elif entry.is_file(follow_symlinks=False):
                size = 0
                try:
                    size = int(entry.stat(follow_symlinks=False).st_size)
                except OSError:
                    pass
                try:
                    os.chmod(entry_path, 0o666)
                except OSError:
                    pass
                try:
                    entry_path.unlink()
                    freed_bytes += size
                    deleted_files += 1
                except OSError:
                    skipped_files += 1
                    progress_state["skipped_bytes"] = int(progress_state.get("skipped_bytes", 0)) + size

                progress_state["seen"] = int(progress_state["seen"]) + 1
                if on_progress is not None:
                    now = time.monotonic()
                    if now - float(progress_state["last_emit"]) >= 0.15:
                        progress_state["last_emit"] = now
                        on_progress(int(progress_state["seen"]))
        except OSError:
            skipped_files += 1

    return freed_bytes, deleted_files, skipped_files


_HEAVY_SERVICING_TASKS = frozenset(
    ("dism_component_cleanup", "dism_restore", "sfc_scan", "defrag_optimize")
)
_SERVICING_TASK_IDS = frozenset(
    ("dism_component_cleanup", "dism_restore", "sfc_scan")
)
_CLEANUP_RECOMMENDED_KEY = "component store cleanup recommended"
_PENDING_REBOOT_MARKERS = (
    "reparo de sistema pendente",
    "system repair pending",
    "requires reboot to complete",
    "reinicialização para ser concluído",
    "reinicializacao para ser concluido",
    "0x800f0821",
    "0x800f0906",
)
_FAST_CMD_TIMEOUTS: dict[str, float] = {
    "flush_dns": 30.0,
    "arp_cache": 30.0,
    "winsock_reset": 30.0,
}


def is_component_cleanup_needed(lines: list[str]) -> bool:
    """Read DISM /English /AnalyzeComponentStore output; True when unsure."""
    for line in lines:
        key, _, value = line.lower().partition(":")
        if _CLEANUP_RECOMMENDED_KEY in key:
            return value.strip() != "no"
    return True


def _terminate_process_tree(proc: subprocess.Popen[bytes]) -> None:
    """Terminate a child process and its Windows process tree without hanging."""
    if proc.poll() is not None:
        return
    try:
        proc.terminate()
        proc.wait(timeout=1.5)
        return
    except (OSError, subprocess.TimeoutExpired):
        pass

    if proc.poll() is None and os.name == "nt":
        creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=creation_flags,
                timeout=4,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            pass

    if proc.poll() is None:
        try:
            proc.kill()
        except OSError:
            pass


def run_command_streaming(
    cmd: list[str],
    cancel_event: threading.Event | None = None,
    on_log: LogCallback | None = None,
    on_proc_started: Callable[[subprocess.Popen[bytes]], None] | None = None,
    skip_event: threading.Event | None = None,
    timeout_seconds: float | None = None,
    idle_timeout_seconds: float | None = None,
) -> int:
    """Run a Windows CLI command hidden, streaming live output lines via on_log."""
    creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    proc = subprocess.Popen(
        cmd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        bufsize=0,
        creationflags=creation_flags,
    )
    if on_proc_started:
        on_proc_started(proc)

    last_activity = [time.monotonic()]

    def _emit_line(line: str) -> None:
        cleaned = line.strip()
        if cleaned and on_log:
            try:
                on_log(cleaned)
            except Exception:
                pass

    def _split_text_lines(text_buf: str) -> str:
        while "\n" in text_buf or "\r" in text_buf:
            idx_n = text_buf.find("\n")
            idx_r = text_buf.find("\r")
            indices = [i for i in (idx_n, idx_r) if i != -1]
            cut = min(indices)
            line = text_buf[:cut]
            if text_buf[cut : cut + 2] == "\r\n":
                text_buf = text_buf[cut + 2 :]
            else:
                text_buf = text_buf[cut + 1 :]
            _emit_line(line)
        return text_buf

    def _reader() -> None:
        assert proc.stdout is not None
        raw_buf = b""
        text_buf = ""
        is_utf16: bool | None = None
        try:
            fd = proc.stdout.fileno()
            while True:
                chunk = os.read(fd, 4096)
                if not chunk:
                    break
                last_activity[0] = time.monotonic()
                raw_buf += chunk
                if is_utf16 is None:
                    if len(raw_buf) < 2:
                        continue
                    is_utf16 = raw_buf.startswith(b"\xff\xfe") or (
                        any(b == 0 for b in raw_buf[1::2])
                        and not any(b == 0 for b in raw_buf[0::2])
                    )

                if is_utf16:
                    even_len = len(raw_buf) & ~1
                    if even_len:
                        piece = (
                            raw_buf[:even_len]
                            .decode("utf-16-le", errors="replace")
                            .lstrip("\ufeff")
                            .replace("\x00", "")
                        )
                        raw_buf = raw_buf[even_len:]
                        text_buf = _split_text_lines(text_buf + piece)
                else:
                    while b"\n" in raw_buf or b"\r" in raw_buf:
                        idx_n = raw_buf.find(b"\n")
                        idx_r = raw_buf.find(b"\r")
                        indices = [i for i in (idx_n, idx_r) if i != -1]
                        cut = min(indices)
                        line_bytes = raw_buf[:cut]
                        if raw_buf[cut : cut + 2] == b"\r\n":
                            raw_buf = raw_buf[cut + 2 :]
                        else:
                            raw_buf = raw_buf[cut + 1 :]
                        _emit_line(decode_windows_output(line_bytes))
        except OSError:
            pass
        finally:
            try:
                proc.stdout.close()
            except OSError:
                pass

        if is_utf16:
            if len(raw_buf) >= 2:
                even_len = len(raw_buf) & ~1
                text_buf += (
                    raw_buf[:even_len]
                    .decode("utf-16-le", errors="replace")
                    .lstrip("\ufeff")
                    .replace("\x00", "")
                )
            if text_buf:
                _emit_line(text_buf)
        elif raw_buf:
            _emit_line(decode_windows_output(raw_buf))

    reader_thread = threading.Thread(target=_reader, daemon=True)
    reader_thread.start()

    started_at = time.monotonic()
    timed_out = False
    idle_timed_out = False
    while True:
        should_stop = (cancel_event is not None and cancel_event.is_set()) or (
            skip_event is not None and skip_event.is_set()
        )
        if should_stop:
            _terminate_process_tree(proc)
            break
        now = time.monotonic()
        if timeout_seconds is not None and (now - started_at) >= timeout_seconds:
            timed_out = True
            _terminate_process_tree(proc)
            _emit_line("Tempo limite atingido; encerrando comando para evitar travamento.")
            break
        if idle_timeout_seconds is not None and (now - last_activity[0]) >= idle_timeout_seconds:
            idle_timed_out = True
            _terminate_process_tree(proc)
            _emit_line("Tempo sem resposta atingido; avançando para a próxima etapa.")
            break
        try:
            proc.wait(timeout=0.2)
            break
        except subprocess.TimeoutExpired:
            continue

    reader_thread.join(timeout=1.0)
    if idle_timed_out:
        return -125
    if timed_out:
        return -124
    return int(proc.returncode if proc.returncode is not None else -1)


class TaskRunner:
    """Executes read-only scans and user-selected optimization tasks."""

    def __init__(self) -> None:
        self._active_proc_lock = threading.Lock()
        self._active_proc: subprocess.Popen[bytes] | None = None

    def terminate_active(self) -> None:
        with self._active_proc_lock:
            proc = self._active_proc
        if proc and proc.poll() is None:
            _terminate_process_tree(proc)

    def _set_active_proc(self, proc: subprocess.Popen[bytes] | None) -> None:
        with self._active_proc_lock:
            self._active_proc = proc

    def scan_all(
        self,
        tasks: list[OptimizationTask],
        cancel_event: threading.Event,
        on_task_scanned: Callable[[str, ScanMetrics], None],
        on_done: Callable[[dict[str, ScanMetrics]], None],
        on_task_scan_start: Callable[[OptimizationTask, int, int], None] | None = None,
        on_task_scan_progress: Callable[[str, int, int], None] | None = None,
    ) -> None:
        results: dict[str, ScanMetrics] = {}
        analyzable_tasks = [t for t in tasks if t.is_analyzable]
        analyzable_total = max(1, len(analyzable_tasks))
        analyzable_idx = 0

        for task in tasks:
            if cancel_event.is_set():
                break
            if not task.is_analyzable:
                metrics = ScanMetrics(exists=True)
            else:
                analyzable_idx += 1
                if on_task_scan_start:
                    on_task_scan_start(task, analyzable_idx, analyzable_total)
                special = measure_special(task.id)
                if special is not None:
                    metrics = special
                elif task.id == "recycle_bin":
                    metrics = query_recycle_bin()
                elif task.id == "registry_cleanup":
                    issues = RegistryCleaner().scan(cancel_event=cancel_event)
                    metrics = ScanMetrics(exists=True, total_bytes=0, file_count=len(issues))
                elif task.id == "delivery_thumb_cache":
                    metrics = self.scan_delivery_thumb_cache(
                        cancel_event=cancel_event,
                        on_progress=(
                            (lambda count, total_b, tid=task.id: on_task_scan_progress(tid, count, total_b))
                            if on_task_scan_progress
                            else None
                        ),
                    )
                else:
                    paths = TaskRegistry.get_target_paths(task.id)
                    progress_cb = (
                        (lambda count, total_b, tid=task.id: on_task_scan_progress(tid, count, total_b))
                        if on_task_scan_progress
                        else None
                    )
                    metrics = scan_directories(
                        paths,
                        cancel_event=cancel_event,
                        on_progress=progress_cb,
                    )
            results[task.id] = metrics
            on_task_scanned(task.id, metrics)
        on_done(results)

    def run_selected(
        self,
        tasks: list[OptimizationTask],
        admin_mode: bool,
        cancel_event: threading.Event,
        on_task_start: Callable[[OptimizationTask, int, int], None],
        on_task_done: Callable[[TaskResult, int, int], None],
        on_log: LogCallback,
        on_all_done: Callable[[list[TaskResult]], None],
        skip_event: threading.Event | None = None,
        on_task_progress: Callable[[float], None] | None = None,
        expected_counts: dict[str, int] | None = None,
    ) -> None:
        results: list[TaskResult] = []
        total = len(tasks)
        counts = expected_counts or {}

        for idx, task in enumerate(tasks, start=1):
            if skip_event is not None:
                skip_event.clear()

            if cancel_event.is_set():
                res = TaskResult(
                    task_id=task.id,
                    status=TaskStatus.CANCELLED,
                    message="Cancelado pelo usuário.",
                )
                results.append(res)
                on_task_done(res, idx, total)
                continue

            on_task_start(task, idx, total)
            on_log(f"--- [{idx}/{total}] {task.title} ---")

            if task.requires_admin and not admin_mode:
                msg = "Ignorado: requer execução como Administrador."
                on_log(msg)
                res = TaskResult(
                    task_id=task.id,
                    status=TaskStatus.REQUIRES_ADMIN,
                    message=msg,
                )
                results.append(res)
                on_task_done(res, idx, total)
                continue

            res = self._execute_single(
                task,
                cancel_event,
                on_log,
                skip_event=skip_event,
                on_task_progress=on_task_progress,
                expected_count=counts.get(task.id, 0),
            )
            results.append(res)
            on_task_done(res, idx, total)

        on_all_done(results)

    @staticmethod
    def scan_delivery_thumb_cache(
        cancel_event: threading.Event | None = None,
        on_progress: Callable[[int, int], None] | None = None,
    ) -> ScanMetrics:
        dir_m = scan_directories(
            _get_delivery_opt_dirs(),
            cancel_event=cancel_event,
            on_progress=on_progress,
        )
        thumb_m = scan_thumbcache_files(cancel_event=cancel_event)
        return ScanMetrics(
            exists=dir_m.exists or thumb_m.exists,
            total_bytes=dir_m.total_bytes + thumb_m.total_bytes,
            file_count=dir_m.file_count + thumb_m.file_count,
            inaccessible_count=dir_m.inaccessible_count + thumb_m.inaccessible_count,
        )

    def _run_delivery_thumb_cache(
        self,
        task: OptimizationTask,
        cancel_event: threading.Event,
        on_log: LogCallback,
        skip_event: threading.Event | None = None,
        on_task_progress: Callable[[float], None] | None = None,
        expected_count: int = 0,
    ) -> TaskResult:
        def _scaled(p: float) -> None:
            if on_task_progress is not None:
                on_task_progress(round(min(70.0, p * 0.7), 1))

        dir_res = self._clean_task_dirs(
            task,
            cancel_event,
            on_log,
            skip_event=skip_event,
            on_task_progress=_scaled,
            expected_count=expected_count,
        )
        if cancel_event.is_set() or (skip_event is not None and skip_event.is_set()):
            return dir_res

        if on_task_progress is not None:
            on_task_progress(75.0)
        explorer_dir = _get_local_app_data() / "Microsoft" / "Windows" / "Explorer"
        on_log(f"Limpando miniaturas em: {explorer_dir}")
        t_freed, t_del, t_skip, t_skip_b = clean_thumbcache_files(
            explorer_dir,
            cancel_event=cancel_event,
            skip_event=skip_event,
        )
        total_freed = dir_res.freed_bytes + t_freed
        total_del = dir_res.deleted_files + t_del
        total_skip = dir_res.skipped_files + t_skip
        total_skip_b = dir_res.skipped_bytes + t_skip_b
        msg = (
            f"Liberados {format_bytes(total_freed)} "
            f"({total_del} arquivos removidos, {total_skip} em uso)."
        )
        on_log(msg)
        return TaskResult(
            task_id=task.id,
            status=TaskStatus.DONE,
            message=msg,
            freed_bytes=total_freed,
            deleted_files=total_del,
            skipped_files=total_skip,
            skipped_bytes=total_skip_b,
        )

    def _execute_single(
        self,
        task: OptimizationTask,
        cancel_event: threading.Event,
        on_log: LogCallback,
        skip_event: threading.Event | None = None,
        on_task_progress: Callable[[float], None] | None = None,
        expected_count: int = 0,
    ) -> TaskResult:
        if task.id == "recycle_bin":
            return self._run_recycle_bin(task, on_log, on_task_progress=on_task_progress)

        if task.id == "windows_old":
            return self._run_windows_old(task, cancel_event, on_log, skip_event=skip_event)

        if task.id == "old_drivers":
            return self._run_old_drivers(
                task,
                cancel_event,
                on_log,
                skip_event=skip_event,
                on_task_progress=on_task_progress,
            )

        if task.id == "reduce_hibernation":
            return self._run_reduce_hibernation(task, on_log)

        if task.id == "windows_suggestions":
            return self._run_windows_suggestions(task, on_log)

        if task.id == "registry_cleanup":
            return self._run_registry_cleanup(
                task,
                cancel_event,
                on_log,
                skip_event=skip_event,
                on_task_progress=on_task_progress,
            )

        if task.id == "delivery_thumb_cache":
            return self._run_delivery_thumb_cache(
                task,
                cancel_event,
                on_log,
                skip_event=skip_event,
                on_task_progress=on_task_progress,
                expected_count=expected_count,
            )

        if task.id == "windows_update_cache":
            return self._run_windows_update_cache(
                task,
                cancel_event,
                on_log,
                skip_event=skip_event,
                on_task_progress=on_task_progress,
                expected_count=expected_count,
            )

        if task.is_analyzable:
            return self._clean_task_dirs(
                task,
                cancel_event,
                on_log,
                skip_event=skip_event,
                on_task_progress=on_task_progress,
                expected_count=expected_count,
            )

        if task.id == "renew_ip":
            return self._run_renew_ip(
                task,
                cancel_event,
                on_log,
                skip_event=skip_event,
                on_task_progress=on_task_progress,
            )

        cmd_map = {
            "flush_dns": ["ipconfig", "/flushdns"],
            "arp_cache": ["netsh", "interface", "ip", "delete", "arpcache"],
            "winsock_reset": ["netsh", "winsock", "reset"],
            "dism_component_cleanup": [
                "DISM",
                "/online",
                "/cleanup-image",
                "/startcomponentcleanup",
                "/NoRestart",
            ],
            "dism_restore": ["DISM", "/online", "/cleanup-image", "/restorehealth", "/NoRestart"],
            "sfc_scan": ["sfc", "/scannow"],
            "defrag_optimize": ["defrag", "/C", "/O"],
        }
        cmd = cmd_map.get(task.id)
        if not cmd:
            return TaskResult(
                task_id=task.id,
                status=TaskStatus.ERROR,
                message="Comando não mapeado.",
                return_code=-1,
            )

        executable = cmd[0]
        if shutil.which(executable) is None:
            msg = f"Utilitário não encontrado no sistema: {executable}"
            on_log(msg)
            return TaskResult(task_id=task.id, status=TaskStatus.ERROR, message=msg, return_code=-1)

        pending_reboot = has_pending_reboot() if task.id in _SERVICING_TASK_IDS else False

        if task.id == "dism_component_cleanup" and not pending_reboot:
            needed = self._analyze_component_store(cancel_event, on_log, skip_event)
            skipped = skip_event is not None and skip_event.is_set()
            if cancel_event.is_set() or skipped:
                return TaskResult(
                    task_id=task.id,
                    status=TaskStatus.CANCELLED,
                    message="Execução cancelada pelo usuário."
                    if cancel_event.is_set()
                    else "Etapa pulada pelo usuário.",
                )
            if not needed:
                msg = "Nada a limpar: o Windows informa que o WinSxS já está em dia."
                on_log(msg)
                return TaskResult(task_id=task.id, status=TaskStatus.DONE, message=msg)

        on_log(f"Executando: {' '.join(cmd)}")
        if pending_reboot:
            on_log(
                "Aviso: reinício pendente detectado — executando com limite de "
                "inatividade (90s) para continuar automaticamente caso o Windows aguarde reinicialização."
            )
        elif task.id in _HEAVY_SERVICING_TASKS:
            on_log("Aviso: esta etapa do Windows pode demorar alguns minutos.")

        idle_limit = (
            90.0
            if pending_reboot
            else (300.0 if task.id in _HEAVY_SERVICING_TASKS else None)
        )
        seen_lines: list[str] = []

        def _capture_log(line: str) -> None:
            seen_lines.append(line)
            on_log(line)

        rc = run_command_streaming(
            cmd,
            cancel_event=cancel_event,
            on_log=_capture_log,
            on_proc_started=self._set_active_proc,
            skip_event=skip_event,
            timeout_seconds=_FAST_CMD_TIMEOUTS.get(task.id),
            idle_timeout_seconds=idle_limit,
        )
        self._set_active_proc(None)

        if cancel_event.is_set():
            return TaskResult(
                task_id=task.id,
                status=TaskStatus.CANCELLED,
                message="Execução cancelada pelo usuário.",
                return_code=rc,
            )

        if skip_event is not None and skip_event.is_set():
            return TaskResult(
                task_id=task.id,
                status=TaskStatus.CANCELLED,
                message="Etapa pulada pelo usuário.",
                return_code=rc,
            )

        if rc == 0:
            msg = "Concluído com sucesso."
            if task.requires_reboot:
                msg += " Reinicie o PC para concluir."
            return TaskResult(
                task_id=task.id,
                status=TaskStatus.DONE,
                message=msg,
                return_code=rc,
                requires_reboot=task.requires_reboot,
            )

        reboot_refusal = any(
            any(marker in ln.lower() for marker in _PENDING_REBOOT_MARKERS)
            for ln in seen_lines
        )
        if task.id in _HEAVY_SERVICING_TASKS and (
            rc == -125 or reboot_refusal or pending_reboot
        ):
            on_log(
                "Aviso: etapa adiada (reinício pendente ou sem resposta). Seguindo para a próxima etapa..."
            )
            return TaskResult(
                task_id=task.id,
                status=TaskStatus.SKIPPED,
                message="Adiado: Windows exige reinício pendente. Seguindo próximas etapas.",
                return_code=rc,
                requires_reboot=True,
            )

        return TaskResult(
            task_id=task.id,
            status=TaskStatus.ERROR,
            message=f"Finalizado com código {rc}. Verifique o log.",
            return_code=rc,
        )

    def _run_tool(
        self,
        cmd: list[str],
        on_log: LogCallback,
        cancel_event: threading.Event | None = None,
        skip_event: threading.Event | None = None,
        timeout_seconds: float = 120.0,
    ) -> int:
        on_log(f"Executando: {' '.join(cmd)}")
        rc = run_command_streaming(
            cmd,
            cancel_event=cancel_event,
            on_log=on_log,
            on_proc_started=self._set_active_proc,
            skip_event=skip_event,
            timeout_seconds=timeout_seconds,
        )
        self._set_active_proc(None)
        return rc

    def revert_task(self, task_id: str, on_log: LogCallback) -> bool:
        return tweaks.revert(task_id, lambda cmd: self._run_tool(cmd, on_log))

    @staticmethod
    def _interrupted(
        task: OptimizationTask,
        cancel_event: threading.Event,
        skip_event: threading.Event | None,
        **totals: int,
    ) -> TaskResult | None:
        if cancel_event.is_set():
            message = "Execução cancelada pelo usuário."
        elif skip_event is not None and skip_event.is_set():
            message = "Etapa pulada pelo usuário."
        else:
            return None
        return TaskResult(task_id=task.id, status=TaskStatus.CANCELLED, message=message, **totals)

    def _run_windows_old(
        self,
        task: OptimizationTask,
        cancel_event: threading.Event,
        on_log: LogCallback,
        skip_event: threading.Event | None = None,
    ) -> TaskResult:
        target = _get_windows_old_dirs()[0]
        if not target.is_dir():
            msg = "Nada a limpar: não há instalação antiga do Windows."
            on_log(msg)
            return TaskResult(task_id=task.id, status=TaskStatus.DONE, message=msg)

        before = scan_directories([target], cancel_event=cancel_event).total_bytes
        subkey = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Explorer\VolumeCaches\Previous Installations"
        flag = "StateFlags0777"
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, subkey, 0, winreg.KEY_SET_VALUE) as key:
                winreg.SetValueEx(key, flag, 0, winreg.REG_DWORD, 2)
        except OSError as exc:
            msg = f"Não foi possível preparar a Limpeza de Disco: {exc}"
            on_log(msg)
            return TaskResult(task_id=task.id, status=TaskStatus.ERROR, message=msg, return_code=-1)

        on_log("Aviso: o Windows pode levar vários minutos para remover a instalação antiga.")
        try:
            rc = self._run_tool(
                ["cleanmgr", "/sagerun:777"],
                on_log,
                cancel_event=cancel_event,
                skip_event=skip_event,
                timeout_seconds=3600.0,
            )
        finally:
            try:
                with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, subkey, 0, winreg.KEY_SET_VALUE) as key:
                    winreg.DeleteValue(key, flag)
            except OSError:
                pass

        remaining = scan_directories([target]).total_bytes if target.is_dir() else 0
        freed = max(0, before - remaining)
        stopped = self._interrupted(task, cancel_event, skip_event, freed_bytes=freed)
        if stopped:
            return stopped
        if target.is_dir() and freed == 0:
            msg = (
                "O Windows não removeu a pasta. Use Configurações > Sistema > "
                "Armazenamento > Arquivos temporários."
            )
            on_log(msg)
            return TaskResult(task_id=task.id, status=TaskStatus.ERROR, message=msg, return_code=rc)
        msg = f"Liberados {format_bytes(freed)} da instalação antiga."
        on_log(msg)
        return TaskResult(task_id=task.id, status=TaskStatus.DONE, message=msg, freed_bytes=freed)

    def _run_old_drivers(
        self,
        task: OptimizationTask,
        cancel_event: threading.Event,
        on_log: LogCallback,
        skip_event: threading.Event | None = None,
        on_task_progress: Callable[[float], None] | None = None,
    ) -> TaskResult:
        found = list_obsolete_drivers()
        if not found:
            msg = "Nenhum driver antigo encontrado."
            on_log(msg)
            return TaskResult(task_id=task.id, status=TaskStatus.DONE, message=msg)

        freed = removed = kept = 0
        for index, (package, size) in enumerate(found, start=1):
            if cancel_event.is_set() or (skip_event is not None and skip_event.is_set()):
                break
            on_log(f"Removendo {package.original} ({package.published})")
            # No /force and no /uninstall: Windows refuses packages a device still uses.
            rc = self._run_tool(["pnputil", "/delete-driver", package.published], on_log)
            if rc == 0:
                removed += 1
                freed += size
            else:
                kept += 1
            if on_task_progress is not None:
                on_task_progress(round(index / len(found) * 100.0, 1))

        totals = {"freed_bytes": freed, "deleted_files": removed, "skipped_files": kept}
        stopped = self._interrupted(task, cancel_event, skip_event, **totals)
        if stopped:
            return stopped
        msg = f"{removed} drivers antigos removidos, {format_bytes(freed)} ({kept} mantidos pelo Windows)."
        on_log(msg)
        status = TaskStatus.DONE if removed else TaskStatus.ERROR
        return TaskResult(task_id=task.id, status=status, message=msg, **totals)

    def _run_reduce_hibernation(self, task: OptimizationTask, on_log: LogCallback) -> TaskResult:
        enabled, reduced, before = tweaks.read_hibernation()
        if not enabled or reduced:
            msg = (
                "Arquivo de hibernação já está reduzido."
                if enabled
                else "Nada a fazer: a hibernação está desligada neste PC."
            )
            on_log(msg)
            return TaskResult(task_id=task.id, status=TaskStatus.DONE, message=msg)

        if not tweaks.reduce_hibernation(lambda cmd: self._run_tool(cmd, on_log)):
            msg = "O Windows não permitiu reduzir o arquivo de hibernação."
            on_log(msg)
            return TaskResult(task_id=task.id, status=TaskStatus.ERROR, message=msg, return_code=-1)

        freed = max(0, before - tweaks.read_hibernation()[2])
        msg = f"Arquivo de hibernação reduzido, {format_bytes(freed)} liberados."
        on_log(msg)
        return TaskResult(task_id=task.id, status=TaskStatus.DONE, message=msg, freed_bytes=freed)

    def _run_windows_suggestions(self, task: OptimizationTask, on_log: LogCallback) -> TaskResult:
        try:
            changed = tweaks.disable_suggestions()
        except OSError as exc:
            msg = f"Falha ao ajustar o registro: {exc}"
            on_log(msg)
            return TaskResult(task_id=task.id, status=TaskStatus.ERROR, message=msg, return_code=-1)
        msg = (
            f"{changed} sugestões desligadas. Vale após sair e entrar no Windows."
            if changed
            else "Sugestões e anúncios já estavam desligados."
        )
        on_log(msg)
        return TaskResult(task_id=task.id, status=TaskStatus.DONE, message=msg)

    def _analyze_component_store(
        self,
        cancel_event: threading.Event,
        on_log: LogCallback,
        skip_event: threading.Event | None = None,
    ) -> bool:
        """Quick read-only check that can spare the much slower cleanup."""
        on_log("Verificando se há componentes antigos para limpar...")
        lines: list[str] = []
        rc = run_command_streaming(
            ["DISM", "/English", "/online", "/cleanup-image", "/analyzecomponentstore", "/NoRestart"],
            cancel_event=cancel_event,
            on_log=lines.append,  # kept out of the console so its % does not drive the progress bar
            on_proc_started=self._set_active_proc,
            skip_event=skip_event,
            idle_timeout_seconds=300.0,
        )
        self._set_active_proc(None)
        return rc != 0 or is_component_cleanup_needed(lines)

    def _clean_task_dirs(
        self,
        task: OptimizationTask,
        cancel_event: threading.Event,
        on_log: LogCallback,
        skip_event: threading.Event | None = None,
        on_task_progress: Callable[[float], None] | None = None,
        expected_count: int = 0,
    ) -> TaskResult:
        paths = TaskRegistry.get_target_paths(task.id)
        total_freed = 0
        total_deleted = 0
        total_skipped = 0
        any_exists = False

        denom = max(expected_count, 0)
        if denom == 0:
            for target in paths:
                try:
                    if target.exists() and target.is_dir():
                        denom += sum(1 for _ in os.scandir(target))
                except OSError:
                    pass
        denom = max(denom, 1)

        def _dir_prog(seen: int) -> None:
            if on_task_progress is None:
                return
            est = max(denom, seen + 1) if seen >= denom else denom
            pct = min(99.0, max(1.0, round((seen / est) * 100.0, 1)))
            on_task_progress(pct)

        dir_state: dict[str, float | int] = {
            "seen": 0,
            "last_emit": time.monotonic(),
            "skipped_bytes": 0,
        }

        for target in paths:
            if cancel_event.is_set() or (skip_event is not None and skip_event.is_set()):
                break
            try:
                target_exists = target.exists()
            except OSError:
                total_skipped += 1
                on_log(f"Acesso negado (requer Admin ou sistema): {target}")
                continue
            if not target_exists:
                on_log(f"Pasta não encontrada (ok): {target}")
                continue
            any_exists = True
            on_log(f"Limpando: {target}")
            if on_task_progress is not None:
                on_task_progress(5.0)
            freed, deleted, skipped = clean_directory_contents(
                target,
                cancel_event=cancel_event,
                on_log=on_log,
                skip_event=skip_event,
                on_progress=_dir_prog,
                _state=dir_state,
            )
            total_freed += freed
            total_deleted += deleted
            total_skipped += skipped

        total_skipped_bytes = int(dir_state.get("skipped_bytes", 0))

        if cancel_event.is_set():
            return TaskResult(
                task_id=task.id,
                status=TaskStatus.CANCELLED,
                message="Limpeza interrompida.",
                freed_bytes=total_freed,
                deleted_files=total_deleted,
                skipped_files=total_skipped,
                skipped_bytes=total_skipped_bytes,
            )

        if skip_event is not None and skip_event.is_set():
            return TaskResult(
                task_id=task.id,
                status=TaskStatus.CANCELLED,
                message="Etapa pulada pelo usuário.",
                freed_bytes=total_freed,
                deleted_files=total_deleted,
                skipped_files=total_skipped,
                skipped_bytes=total_skipped_bytes,
            )

        if not any_exists:
            msg = "Nenhum arquivo de cache encontrado."
            on_log(msg)
            return TaskResult(task_id=task.id, status=TaskStatus.DONE, message=msg)

        msg = (
            f"Liberados {format_bytes(total_freed)} "
            f"({total_deleted} arquivos removidos, {total_skipped} em uso)."
        )
        on_log(msg)
        return TaskResult(
            task_id=task.id,
            status=TaskStatus.DONE,
            message=msg,
            freed_bytes=total_freed,
            deleted_files=total_deleted,
            skipped_files=total_skipped,
            skipped_bytes=total_skipped_bytes,
        )

    def _run_recycle_bin(
        self,
        task: OptimizationTask,
        on_log: LogCallback,
        on_task_progress: Callable[[float], None] | None = None,
    ) -> TaskResult:
        pre = query_recycle_bin()
        if pre.file_count == 0 and pre.total_bytes == 0:
            msg = "Lixeira já está vazia."
            on_log(msg)
            return TaskResult(task_id=task.id, status=TaskStatus.DONE, message=msg)

        if on_task_progress is not None:
            on_task_progress(50.0)
        ok, hr = empty_recycle_bin()
        if ok:
            msg = f"Lixeira esvaziada: {format_bytes(pre.total_bytes)} ({pre.file_count} itens)."
            on_log(msg)
            return TaskResult(
                task_id=task.id,
                status=TaskStatus.DONE,
                message=msg,
                freed_bytes=pre.total_bytes,
                deleted_files=pre.file_count,
            )

        msg = f"Não foi possível esvaziar a Lixeira (código {hr})."
        on_log(msg)
        return TaskResult(
            task_id=task.id,
            status=TaskStatus.ERROR,
            message=msg,
            return_code=hr,
        )

    def _run_registry_cleanup(
        self,
        task: OptimizationTask,
        cancel_event: threading.Event,
        on_log: LogCallback,
        skip_event: threading.Event | None = None,
        on_task_progress: Callable[[float], None] | None = None,
    ) -> TaskResult:
        cleaner = RegistryCleaner()
        issues = cleaner.scan(cancel_event=cancel_event)
        if cancel_event.is_set():
            return TaskResult(
                task_id=task.id,
                status=TaskStatus.CANCELLED,
                message="Análise do registro cancelada.",
            )
        if skip_event is not None and skip_event.is_set():
            return TaskResult(
                task_id=task.id,
                status=TaskStatus.CANCELLED,
                message="Etapa pulada pelo usuário.",
            )
        if not issues:
            msg = "Nenhum erro órfão encontrado no registro."
            on_log(msg)
            return TaskResult(task_id=task.id, status=TaskStatus.DONE, message=msg)

        try:
            removed, skipped, backup_path = cleaner.clean(
                issues,
                cancel_event=cancel_event,
                on_log=on_log,
                skip_event=skip_event,
                on_progress=on_task_progress,
            )
        except OSError as exc:
            msg = f"Falha ao gerar backup .reg; limpeza abortada por segurança: {exc}"
            on_log(msg)
            return TaskResult(
                task_id=task.id,
                status=TaskStatus.ERROR,
                message=msg,
                return_code=-1,
            )

        if cancel_event.is_set():
            return TaskResult(
                task_id=task.id,
                status=TaskStatus.CANCELLED,
                message="Limpeza do registro cancelada.",
                deleted_files=removed,
                skipped_files=skipped,
            )
        if skip_event is not None and skip_event.is_set():
            return TaskResult(
                task_id=task.id,
                status=TaskStatus.CANCELLED,
                message="Etapa pulada pelo usuário.",
                deleted_files=removed,
                skipped_files=skipped,
            )

        backup_note = f" Backup: {backup_path.name}" if backup_path else ""
        msg = f"{removed} entradas órfãs removidas ({skipped} ignoradas).{backup_note}"
        on_log(msg)
        return TaskResult(
            task_id=task.id,
            status=TaskStatus.DONE,
            message=msg,
            deleted_files=removed,
            skipped_files=skipped,
        )

    def _run_windows_update_cache(
        self,
        task: OptimizationTask,
        cancel_event: threading.Event,
        on_log: LogCallback,
        skip_event: threading.Event | None = None,
        on_task_progress: Callable[[float], None] | None = None,
        expected_count: int = 0,
    ) -> TaskResult:
        stopped_service = False
        on_log("Pausando serviço Windows Update (wuauserv)...")
        rc_stop = run_command_streaming(
            ["net", "stop", "wuauserv"],
            cancel_event=None,
            on_log=on_log,
            on_proc_started=self._set_active_proc,
            timeout_seconds=35.0,
        )
        self._set_active_proc(None)
        if rc_stop == 0:
            stopped_service = True
        if on_task_progress is not None:
            on_task_progress(10.0)

        def _scaled_dir_prog(pct: float) -> None:
            if on_task_progress is not None:
                on_task_progress(round(15.0 + (pct / 100.0) * 75.0, 1))

        try:
            return self._clean_task_dirs(
                task,
                cancel_event,
                on_log,
                skip_event=skip_event,
                on_task_progress=_scaled_dir_prog,
                expected_count=expected_count,
            )
        finally:
            if stopped_service:
                if on_task_progress is not None:
                    on_task_progress(95.0)
                on_log("Reiniciando serviço Windows Update (wuauserv)...")
                run_command_streaming(
                    ["net", "start", "wuauserv"],
                    cancel_event=None,
                    on_log=on_log,
                    on_proc_started=self._set_active_proc,
                    timeout_seconds=35.0,
                )
                self._set_active_proc(None)

    def _run_renew_ip(
        self,
        task: OptimizationTask,
        cancel_event: threading.Event,
        on_log: LogCallback,
        skip_event: threading.Event | None = None,
        on_task_progress: Callable[[float], None] | None = None,
    ) -> TaskResult:
        on_log("Executando: ipconfig /release")
        rc_rel = run_command_streaming(
            ["ipconfig", "/release"],
            cancel_event=cancel_event,
            on_log=on_log,
            on_proc_started=self._set_active_proc,
            skip_event=skip_event,
            timeout_seconds=45.0,
        )
        self._set_active_proc(None)
        if on_task_progress is not None:
            on_task_progress(50.0)

        # Always run /renew after /release so the user is not left without network connectivity
        on_log("Executando: ipconfig /renew")
        rc_ren = run_command_streaming(
            ["ipconfig", "/renew"],
            cancel_event=None,
            on_log=on_log,
            on_proc_started=self._set_active_proc,
            timeout_seconds=45.0,
        )
        self._set_active_proc(None)

        if cancel_event.is_set():
            return TaskResult(
                task_id=task.id,
                status=TaskStatus.CANCELLED,
                message="Cancelado após restaurar renovação de IP.",
                return_code=rc_ren,
            )

        if skip_event is not None and skip_event.is_set():
            return TaskResult(
                task_id=task.id,
                status=TaskStatus.CANCELLED,
                message="Etapa pulada após restaurar renovação de IP.",
                return_code=rc_ren,
            )

        if rc_rel == 0 and rc_ren == 0:
            return TaskResult(
                task_id=task.id,
                status=TaskStatus.DONE,
                message="Endereço IP liberado e renovado com sucesso.",
                return_code=0,
            )

        return TaskResult(
            task_id=task.id,
            status=TaskStatus.ERROR,
            message=f"Renovação finalizada (release={rc_rel}, renew={rc_ren}).",
            return_code=rc_ren or rc_rel,
        )
