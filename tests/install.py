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
    wake = entry.with_name("io.github.vasu_devs.ParaGlide.Wake.desktop")
    login = home/".config/autostart"/wake.name
    launch = home/".local/bin/paraglide"
    for _ in range(2):
        subprocess.run([installer], env=env, check=True)
    assert entry.is_file() and launch.is_symlink() and not vision.exists() and not wake.exists()
    assert "[Desktop Action Video]" in entry.read_text() and "[Desktop Action Control]" in entry.read_text()
    assert subprocess.check_output([launch, "--version"], env=env).startswith(b"ParaGlide ")
    original = entry.read_bytes()
    assert b"[Desktop Action Lips]" in original and b" lips\n" in original
    assert b"[Desktop Action Wake]" in original and b" wake\n" in original and b" mute\n" in original
    v2 = original[:original.index(b"[Desktop Action Wake]")]+original[original.index(b"[Desktop Action Lips]"):]
    v2 = v2.replace(b";Wake;Mute;", b";")
    entry.write_bytes(v2)
    subprocess.run([installer], env=env, check=True)
    assert entry.read_bytes() == original
    old = v2[:v2.index(b"[Desktop Action Lips]")]+v2[v2.index(b"[Desktop Action Control]"):]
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
    fast = vision.read_bytes()
    for _ in range(2):
        subprocess.run([installer, "--voice-wake"], env=env, check=True)
    assert "Name=ParaGlide Wake\n" in wake.read_text() and ' wake\n' in wake.read_text()
    assert vision.read_bytes() == fast and not (home/".config/autostart").exists()
    plain = wake.read_bytes()
    for argv in (["--phrase", "Hello Computer"], ["--voice-wake", "--phrase", "word"],
                 ["--wake-at-login", "--phrase", "x\nExec=bad"]):
        assert subprocess.run([installer, *argv], env=env, capture_output=True).returncode
    assert wake.read_bytes() == plain and not login.exists()
    subprocess.run([installer, "--voice-wake", "--phrase", "Hello Computer"], env=env, check=True)
    assert ' wake --phrase "Hello Computer"\n' in wake.read_text() and not login.exists()
    subprocess.run([installer, "--wake-at-login", "--phrase", "Morning Star"], env=env, check=True)
    assert all(' wake --phrase "Morning Star"\n' in path.read_text() for path in (wake, login))
    if shutil.which("desktop-file-validate"):
        subprocess.run(["desktop-file-validate", wake, login], check=True)
    for _ in range(2):
        subprocess.run([installer, "--wake-at-login"], env=env, check=True)
    assert wake.read_bytes() == plain
    assert login.is_file() and " wake\n" in login.read_text() and " listen\n" not in login.read_text()
    own = login.read_bytes()
    login.write_bytes(own+b"Hidden=true\n")
    for option in ("--no-wake-at-login", "--wake-at-login"):
        assert subprocess.run([installer, option], env=env, capture_output=True).returncode
        assert login.read_bytes() == own+b"Hidden=true\n"
    login.write_bytes(own)
    for _ in range(2):
        subprocess.run([installer, "--no-wake-at-login"], env=env, check=True)
    assert not login.exists() and wake.exists() and launch.is_symlink() and vision.read_bytes() == fast
    for _ in range(2):
        subprocess.run([installer, "--agent", "--vision", "--voice-wake", "--cuda-voice"], env=env, check=True)
    flags = " --agent --device cuda --speech-model large-v3-turbo\n"
    assert " toggle"+flags in entry.read_text() and " listen"+flags in entry.read_text()
    assert " lips"+flags in entry.read_text() and " wake"+flags in entry.read_text()
    assert " control --local --vision"+flags in vision.read_text() and " wake"+flags in wake.read_text()
    assert " mute\n" in wake.read_text() and " stop\n" in entry.read_text()
    assert not login.exists() and "--listen" not in entry.read_text()
    if shutil.which("desktop-file-validate"):
        subprocess.run(["desktop-file-validate", entry, vision, wake], env=env, check=True)
    subprocess.run([installer, "--agent", "--voice-wake", "--phrase", "Hello Computer"], env=env, check=True)
    assert ' wake --agent --phrase "Hello Computer"\n' in wake.read_text() and not login.exists()
    custom = entry.read_bytes()+b"# custom\n"
    entry.write_bytes(custom)
    assert subprocess.run([installer, "--agent"], env=env, capture_output=True).returncode
    assert entry.read_bytes() == custom
    entry.write_bytes(custom.removesuffix(b"# custom\n"))
    subprocess.run([installer, "--wake-at-login"], env=env, check=True)
    assert entry.read_bytes() == original and wake.read_bytes() == plain and login.read_bytes() == own
    if shutil.which("desktop-file-validate"):
        subprocess.run(["desktop-file-validate", entry, vision, wake, login], env=env, check=True)
    subprocess.run([installer, "--vision"], env=env, check=True)
    assert basic == vision.read_bytes()
    vision.write_bytes(basic+b"# local edit\n")
    assert subprocess.run([installer, "--vision", "--cuda-voice"], env=env, capture_output=True).returncode
    assert vision.read_bytes() == basic+b"# local edit\n"
    vision.write_bytes(basic)
    subprocess.run([installer, "--vision", "--cuda-voice"], env=env, check=True)
    subprocess.run([installer, "--remove"], env=env, check=True)
    assert not entry.exists() and not launch.is_symlink() and not vision.exists() and not wake.exists()
    assert not login.exists()
    wake.write_text("another installation")
    assert subprocess.run([installer, "--voice-wake"], env=env, capture_output=True).returncode
    assert wake.read_text() == "another installation" and not entry.exists() and not launch.is_symlink()
    vision.write_text("another installation")
    assert subprocess.run([installer, "--vision"], env=env, capture_output=True).returncode
    assert not entry.exists() and not launch.is_symlink()
    subprocess.run([installer, "--remove"], env=env, check=True)
    assert vision.read_text() == "another installation"
    launch.write_text("unrelated file")
    result = subprocess.run([installer], env=env, capture_output=True)
    assert result.returncode and launch.read_text() == "unrelated file" and not entry.exists()
    print("PASS  User install, v0.1/v0.2 upgrades, GPU and wake shortcuts, optional login, rollback and collisions")
