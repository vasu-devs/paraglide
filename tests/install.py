"""Run the user installer in a temporary home. No real desktop is changed."""
from pathlib import Path
import shutil
import subprocess
import tempfile

source = Path(__file__).resolve().parents[1]
with tempfile.TemporaryDirectory(prefix="paraglide install ") as tmp:
    home = Path(tmp)
    checkout = home/"Example project"
    for folder in ("bin", "assets", "paraglide"):
        shutil.copytree(source/folder, checkout/folder, ignore=shutil.ignore_patterns("__pycache__"))
    env = {"PATH": "/usr/bin:/bin", "HOME": tmp, "XDG_DATA_HOME": str(home/"data"), "LC_ALL": "C.UTF-8"}
    installer = str(checkout/"bin/install-desktop")
    entry = home/"data/applications/io.github.vasu_devs.ParaGlide.desktop"
    launch = home/".local/bin/paraglide"
    for _ in range(2):
        subprocess.run([installer], env=env, check=True)
    assert entry.is_file() and launch.is_symlink()
    assert "[Desktop Action Video]" in entry.read_text() and "[Desktop Action Control]" in entry.read_text()
    assert subprocess.check_output([launch, "--version"], env=env).startswith(b"ParaGlide ")
    if shutil.which("desktop-file-validate"):
        subprocess.run(["desktop-file-validate", entry], env=env, check=True)
    subprocess.run([installer, "--remove"], env=env, check=True)
    assert not entry.exists() and not launch.is_symlink()
    launch.write_text("unrelated file")
    result = subprocess.run([installer], env=env, capture_output=True)
    assert result.returncode and launch.read_text() == "unrelated file" and not entry.exists()
    print("PASS  User install, paths with spaces, launcher, validation, removal and collision handling")
