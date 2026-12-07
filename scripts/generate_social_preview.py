"""Generate 1280x640 GitHub Social Preview banner (assets/social-preview.png) via headless Edge."""

from __future__ import annotations

import base64
from pathlib import Path
import struct
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from optimizer.app import find_app_browser  # noqa: E402


def _b64_png(path: Path) -> str:
    return "data:image/png;base64," + base64.b64encode(path.read_bytes()).decode("ascii")


def build_html(icon_uri: str, preview_uri: str) -> str:
    return f"""<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="utf-8" />
<style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  html, body {{
    width: 1280px;
    height: 640px;
    overflow: hidden;
    font-family: "Segoe UI", system-ui, -apple-system, sans-serif;
    background: #09101d;
    color: #f8fafc;
  }}
  .canvas {{
    position: relative;
    width: 1280px;
    height: 640px;
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding: 54px 62px;
    background:
      radial-gradient(circle at 16% 22%, rgba(56, 189, 248, 0.24), transparent 46%),
      radial-gradient(circle at 82% 78%, rgba(16, 185, 129, 0.22), transparent 50%),
      radial-gradient(circle at 55% 15%, rgba(139, 92, 246, 0.16), transparent 42%),
      linear-gradient(135deg, #09101d 0%, #0f172a 55%, #0c192c 100%);
  }}
  .grid-overlay {{
    position: absolute;
    inset: 0;
    background-image:
      linear-gradient(rgba(255, 255, 255, 0.03) 1px, transparent 1px),
      linear-gradient(90deg, rgba(255, 255, 255, 0.03) 1px, transparent 1px);
    background-size: 40px 40px;
    mask-image: linear-gradient(180deg, rgba(0, 0, 0, 0.55), transparent 90%);
  }}
  .left {{
    position: relative;
    z-index: 2;
    width: 530px;
    display: flex;
    flex-direction: column;
    gap: 22px;
  }}
  .brand-row {{
    display: flex;
    align-items: center;
    gap: 18px;
  }}
  .brand-icon {{
    width: 78px;
    height: 78px;
    border-radius: 20px;
    box-shadow: 0 14px 36px rgba(14, 165, 233, 0.35), 0 0 0 1px rgba(255, 255, 255, 0.18);
  }}
  .eyebrow {{
    display: inline-block;
    font-size: 12px;
    font-weight: 700;
    letter-spacing: 0.14em;
    text-transform: uppercase;
    color: #38bdf8;
    margin-bottom: 4px;
  }}
  h1 {{
    font-size: 44px;
    font-weight: 800;
    letter-spacing: -0.025em;
    line-height: 1.08;
    background: linear-gradient(180deg, #ffffff 0%, #cbd5e1 100%);
    -webkit-background-clip: text;
    -webkit-text-fill-color: transparent;
  }}
  .subtitle {{
    font-size: 20px;
    line-height: 1.46;
    color: #94a3b8;
    font-weight: 500;
  }}
  .pills {{
    display: flex;
    flex-wrap: wrap;
    gap: 10px;
    margin-top: 6px;
  }}
  .pill {{
    display: inline-flex;
    align-items: center;
    gap: 8px;
    padding: 9px 15px;
    border-radius: 999px;
    font-size: 13.5px;
    font-weight: 700;
    background: rgba(255, 255, 255, 0.08);
    border: 1px solid rgba(255, 255, 255, 0.16);
    color: #e2e8f0;
    box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.15);
  }}
  .pill .dot {{
    width: 8px;
    height: 8px;
    border-radius: 50%;
  }}
  .pill--cyan .dot {{ background: #38bdf8; box-shadow: 0 0 8px #38bdf8; }}
  .pill--emerald .dot {{ background: #34d399; box-shadow: 0 0 8px #34d399; }}
  .pill--violet .dot {{ background: #a78bfa; box-shadow: 0 0 8px #a78bfa; }}
  .pill--amber .dot {{ background: #fbbf24; box-shadow: 0 0 8px #fbbf24; }}
  .right {{
    position: relative;
    z-index: 2;
    width: 615px;
    display: flex;
    align-items: center;
    justify-content: flex-end;
  }}
  .preview-glow {{
    position: absolute;
    inset: -24px;
    border-radius: 28px;
    background: radial-gradient(circle, rgba(56, 189, 248, 0.25), rgba(16, 185, 129, 0.14), transparent 72%);
    filter: blur(22px);
    z-index: 0;
  }}
  .preview-frame {{
    position: relative;
    z-index: 1;
    width: 605px;
    padding: 10px;
    border-radius: 20px;
    background: rgba(255, 255, 255, 0.07);
    border: 1px solid rgba(255, 255, 255, 0.2);
    box-shadow: 0 28px 64px rgba(2, 6, 23, 0.72), inset 0 1px 0 rgba(255, 255, 255, 0.22);
    transform: perspective(1400px) rotateY(-4deg) rotateX(1deg);
  }}
  .preview-frame img {{
    display: block;
    width: 100%;
    height: auto;
    border-radius: 12px;
  }}
</style>
</head>
<body>
  <div class="canvas">
    <div class="grid-overlay"></div>
    <section class="left">
      <div class="brand-row">
        <img class="brand-icon" src="{icon_uri}" alt="Driftweb Optimizer" />
        <div>
          <span class="eyebrow">Open Source · Windows Desktop</span>
          <h1>Driftweb Optimizer</h1>
        </div>
      </div>
      <p class="subtitle">
        Limpeza, Análise e Otimização Inteligente para Windows 10/11
      </p>
      <div class="pills">
        <span class="pill pill--emerald"><span class="dot"></span>16 Módulos</span>
        <span class="pill pill--cyan"><span class="dot"></span>Auto-Update</span>
        <span class="pill pill--violet"><span class="dot"></span>Zero Dependências</span>
        <span class="pill pill--amber"><span class="dot"></span>Windows 10/11</span>
      </div>
    </section>
    <section class="right">
      <div class="preview-glow"></div>
      <div class="preview-frame">
        <img src="{preview_uri}" alt="Interface do Driftweb Optimizer" />
      </div>
    </section>
  </div>
</body>
</html>
"""


def generate_social_preview(out_path: Path | None = None) -> Path:
    dest = out_path or (ROOT / "assets" / "social-preview.png")
    icon_uri = _b64_png(ROOT / "assets" / "driftweb-optimizer.png")
    preview_uri = _b64_png(ROOT / "docs" / "preview.png")

    browser_exe, _ = find_app_browser()
    if not browser_exe:
        raise RuntimeError("Microsoft Edge or Google Chrome not found for headless screenshot.")

    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", suffix=".html", encoding="utf-8", delete=False) as tf:
        tf.write(build_html(icon_uri, preview_uri))
        html_path = Path(tf.name)

    try:
        subprocess.run(
            [
                browser_exe,
                "--headless",
                "--disable-gpu",
                "--window-size=1280,640",
                "--force-device-scale-factor=1",
                "--hide-scrollbars",
                f"--screenshot={dest}",
                html_path.as_uri(),
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=20,
        )
    finally:
        html_path.unlink(missing_ok=True)

    raw = dest.read_bytes()
    w, h = struct.unpack(">II", raw[16:24])
    if (w, h) != (1280, 640):
        raise RuntimeError(f"Expected 1280x640 PNG, got {w}x{h}")
    return dest


if __name__ == "__main__":
    out = generate_social_preview()
    print(f"Generated {out} ({out.stat().st_size} bytes)")
