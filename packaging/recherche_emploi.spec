# Construction PyInstaller (mode dossier) de l'application de bureau.
# Lancer depuis la racine du dépôt : pyinstaller packaging/recherche_emploi.spec
import os

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

hidden = (
    collect_submodules("uvicorn")
    + collect_submodules("keyring.backends")
    + collect_submodules("anyio")
    + ["multipart", "python_multipart"]
)

a = Analysis(
    ["../recherche_emploi.py"],
    pathex=[".."],
    # support.txt : adresse « Transmettre Log », écrite par GitHub Actions, jamais dans le dépôt.
    datas=[("../app/static", "app/static")] + collect_data_files("docx")
    + ([("../app/support.txt", "app")] if os.path.exists("app/support.txt") else []),
    hiddenimports=hidden,
    excludes=["pytest", "tkinter"],
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="RechercheEmploi",
    console=False,
)
coll = COLLECT(exe, a.binaries, a.datas, name="RechercheEmploi")
