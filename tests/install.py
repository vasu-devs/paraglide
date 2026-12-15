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
    vision = entry.with_name("io.github.vasu_devs.ParaGlide.Control.desktop")
    launch = home/".local/bin/paraglide"
    for _ in range(2):
        subprocess.run([installer], env=env, check=True)
    assert entry.is_file() and launch.is_symlink() and not vision.exists()
    assert "[Desktop Action Video]" in entry.read_text() and "[Desktop Action Control]" in entry.read_text()
    assert subprocess.check_output([launch, "--version"], env=env).startswith(b"ParaGlide ")
    original = entry.read_bytes()
    assert b"[Desktop Action Lips]" in original and b" lips\n" in original
    old = original[:original.index(b"[Desktop Action Lips]")]+original[original.index(b"[Desktop Action Control]"):]
    old = old.replace(b";Lips;", b";").replace(b"spoken, silent or", b"spoken or")
    entry.write_bytes(old+b"# user change\n")
    assert subprocess.run([installer], env=env, capture_output=True).returncode
    assert entry.read_bytes() == old+b"# user change\n"
    entry.write_bytes(old)
    subprocess.run([installer], env=env, check=True)
    assert entry.read_bytes() == original
    for _ in range(2):
        subprocess.run([installer, "--vision"], env=env, check=True)
    assert entry.read_bytes() == original
    assert " control --local --vision\n" in vision.read_text() and "--listen" not in vision.read_text()
    basic = vision.read_bytes()
    assert subprocess.run([installer, "--cuda-voice"], env=env, capture_output=True).returncode
    for _ in range(2):
        subprocess.run([installer, "--vision", "--cuda-voice"], env=env, check=True)
    assert entry.read_bytes() == original
    assert " --device cuda --speech-model large-v3-turbo\n" in vision.read_text()
    assert "--listen" not in vision.read_text()
    if shutil.which("desktop-file-validate"):
        subprocess.run(["desktop-file-validate", entry, vision], env=env, check=True)
    subprocess.run([installer, "--vision"], env=env, check=True)
    assert basic == vision.read_bytes()
    vision.write_bytes(basic+b"# local edit\n")
    assert subprocess.run([installer, "--vision", "--cuda-voice"], env=env, capture_output=True).returncode
    assert vision.read_bytes() == basic+b"# local edit\n"
    vision.write_bytes(basic)
    subprocess.run([installer, "--vision", "--cuda-voice"], env=env, check=True)
    subprocess.run([installer, "--remove"], env=env, check=True)
    assert not entry.exists() and not launch.is_symlink() and not vision.exists()
    vision.write_text("another installation")
    assert subprocess.run([installer, "--vision"], env=env, capture_output=True).returncode
    assert not entry.exists() and not launch.is_symlink()
    subprocess.run([installer, "--remove"], env=env, check=True)
    assert vision.read_text() == "another installation"
    launch.write_text("unrelated file")
    result = subprocess.run([installer], env=env, capture_output=True)
    assert result.returncode and launch.read_text() == "unrelated file" and not entry.exists()
    print("PASS  User install, CUDA voice opt-in and rollback, validation, removal and collision handling")
