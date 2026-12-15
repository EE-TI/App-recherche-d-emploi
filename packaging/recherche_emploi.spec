# Construction PyInstaller (mode dossier) de l'application de bureau.
# Lancer depuis la racine du dépôt : pyinstaller packaging/recherche_emploi.spec
from PyInstaller.utils.hooks import collect_submodules

hidden = (
    collect_submodules("uvicorn")
    + collect_submodules("keyring.backends")
    + ["multipart", "python_multipart"]
)

a = Analysis(
    ["../recherche_emploi.py"],
    pathex=[".."],
    datas=[("../app/static", "app/static")],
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
