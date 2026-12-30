# PyInstaller spec for the standalone Skywatcher desktop build.
#   PRII_CONSOLE=1 pyinstaller desktop/pyinstaller.spec --distpath dist-smoke   (console, CI smoke)
#   pyinstaller desktop/pyinstaller.spec --distpath dist-desktop                (windowed release)
# The bundle mirrors the repo layout so server/backend/main.py finds the
# committed artifacts (data/reference, exports, reports) at their normal paths.

import os
import sys
from pathlib import Path

REPO_ROOT = Path(SPECPATH).resolve().parent
APP_NAME = "PRII-SKYWATCHER"

# Branding is generated from assets/branding/icon.png by
# thehub-pr/tools/build_program_icons.py, so the frozen build, the committed
# PRII-*.app bundle and the web favicons all trace back to one master.
BRANDING = REPO_ROOT / "assets" / "branding"
# PyInstaller wants .ico on Windows and .icns on macOS; it warns and ignores the
# argument on other platforms, so leave it unset there.
EXE_ICON = str(BRANDING / "icon.ico") if sys.platform == "win32" else None

# Windowed by default (no console window for double-click users). CI sets
# PRII_CONSOLE=1 to build a console binary it can smoke-test with visible stdio.
CONSOLE = os.environ.get("PRII_CONSOLE") == "1"

datas = [
    (str(REPO_ROOT / "frontend" / "dist"), "frontend/dist"),
    (str(REPO_ROOT / "data" / "reference"), "data/reference"),
    (str(REPO_ROOT / "data" / "flight_acquisition"), "data/flight_acquisition"),
    # Municipality boundaries: /api/geo/municipios.geojson and the Sky Cameras
    # coverage/validation (78 names) both read this file.
    (str(REPO_ROOT / "data" / "geo"), "data/geo"),
    (str(BRANDING / "icon-256.png"), "assets/branding"),
]
for extra in ("exports", "reports"):
    d = REPO_ROOT / extra
    if d.exists():
        datas.append((str(d), extra))

# PR Grid V2 Cell_Profile API (server/backend/grid_v2_api.py): it resolves its pin
# and repository identity relative to the bundle root and imports the shared
# runtime from federation/spatial via sys.path, which PyInstaller cannot follow.
datas += [
    (str(REPO_ROOT / "federation.json"), "."),
    (
        str(REPO_ROOT / "federation" / "spatial" / "pr_grid_geographic_v2.pin.json"),
        "federation/spatial",
    ),
]

# Scene Sweep (/api/satim/scene-sweep) and the VAE catalog read these through
# skywatcher.core.resource_root.
for resource in (
    "schemas/satim_scene_sweep_v0_1.schema.json",
    # Run by the migrations when a database is created or upgraded (flight
    # archive, imported tracks, ADS-B recorder).
    "schemas/database_schema.sql",
    "schemas/adsb_state_vectors.sql",
    "schemas/flight_corpus.sql",
    "schemas/imported_tracks.sql",
    "schemas/adsb_recorder.sql",
    "configs/visual_reasoning/satim_vae_capability_catalog_v0_1.json",
):
    datas.append((str(REPO_ROOT / resource), str(Path(resource).parent)))
GRID_V2_SPATIAL = str(REPO_ROOT / "federation" / "spatial")

a = Analysis(
    [str(REPO_ROOT / "desktop" / "launch.py")],
    pathex=[str(REPO_ROOT), str(REPO_ROOT / "src"), GRID_V2_SPATIAL],
    datas=datas,
    hiddenimports=[
        "server.backend.grid_v2_api",
        "pr_grid_v2_runtime",
        "uvicorn.logging",
        "uvicorn.loops.auto",
        "uvicorn.protocols.http.auto",
        "uvicorn.protocols.websockets.auto",
        "uvicorn.lifespan.on",
        "desktop.app_server",
        "server.backend.main",
        "skywatcher.fr24.database",
        "skywatcher.fr24.database_migrations",
        "skywatcher.fr24.flight_corpus",
        "skywatcher.fr24.flight_coverage",
        "skywatcher.fr24.acquisition_receipts",
        # Sky Target Finder (/api/space-track/sky/*), listed like the modules above;
        # the router imports skywatcher.core.sky inside an ImportError guard.
        "skywatcher.core.sky",
        "skywatcher.core.sky.catalog",
        "skywatcher.core.sky.chart",
        "skywatcher.core.sky.ephemeris",
        "skywatcher.core.sky.filters",
        "skywatcher.core.sky.satellites",
        "skywatcher.core.sky.service",
        # Sky Cameras (/api/sky-cameras/*); python-multipart parses its uploads.
        "server.backend.cameras_router",
        "skywatcher.core.cameras",
        "skywatcher.core.cameras.catalog",
        "skywatcher.core.cameras.submissions",
        "skywatcher.core.cameras.validation",
        "multipart",
        "python_multipart",
        "astronomy",
        "sgp4.api",
        "sgp4.omm",
        # Shared desktop-wrapper runtime (thehub-pr/packages/prii_desktop),
        # imported by the desktop/ shims — bundle it into the frozen build.
        "prii_desktop",
        "prii_desktop.launcher",
        "prii_desktop.appserver",
        "prii_desktop.config",
        "prii_desktop.setup_center",
        "prii_desktop.launchpad",
    ],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    exclude_binaries=True,
    name=APP_NAME,
    console=CONSOLE,
    icon=EXE_ICON,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    name=APP_NAME,
)

if sys.platform == "darwin":
    app = BUNDLE(
        coll,
        name=f"{APP_NAME}.app",
        icon=str(BRANDING / "AppIcon.icns"),
        bundle_identifier="pr.prii.skywatcher",
        info_plist={
            "CFBundleDisplayName": "Skywatcher",
            "CFBundleName": "Skywatcher",
        },
    )
