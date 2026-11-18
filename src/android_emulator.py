"""Android SDK emulator support for macOS (no GUI dependencies)."""

from pathlib import Path
import shlex
import subprocess


def adb_path(emulator_path):
    return str(Path(emulator_path).expanduser().resolve().parent.parent / "platform-tools" / "adb")


def launch_command(emulator_path, avd, serial):
    if not avd:
        raise ValueError("请在 GENERAL.EMU_AVD 中指定 AVD 名称")
    prefix, separator, port_text = serial.partition("-")
    if prefix != "emulator" or not separator or not port_text.isdigit():
        raise ValueError("Android SDK 模拟器的 ADB_ADRESS 必须为 emulator-<端口>")
    port = int(port_text)
    if port < 5554 or port > 5584 or port % 2:
        raise ValueError("模拟器端口必须是 5554 至 5584 的偶数")
    return [str(Path(emulator_path).expanduser()), "-avd", avd, "-port", str(port)]


def running_pids(emulator_path, avd):
    """Find only the configured SDK's QEMU process and exact AVD name."""
    result = subprocess.run(["ps", "-axo", "pid=,command="],
                            capture_output=True, text=True, check=True)
    qemu_dir = str(Path(emulator_path).expanduser().resolve().parent / "qemu") + "/"
    pids = []
    for line in result.stdout.splitlines():
        parts = line.strip().split(None, 1)
        if len(parts) != 2 or not parts[1].startswith(qemu_dir):
            continue
        args = shlex.split(parts[1])
        if any(args[i:i + 2] == ["-avd", avd] for i in range(len(args) - 1)):
            pids.append(int(parts[0]))
    return pids


def stop_emulator(emulator_path, avd, serial):
    adb = adb_path(emulator_path)
    # Verify the device identity before issuing a shutdown command.
    try:
        result = subprocess.run([adb, "-s", serial, "emu", "avd", "name"],
                                capture_output=True, text=True, timeout=10)
    except subprocess.TimeoutExpired:
        result = subprocess.CompletedProcess([], 1, stdout="")
    if result.returncode == 0 and result.stdout.splitlines()[:1] == [avd]:
        subprocess.run([adb, "-s", serial, "emu", "kill"],
                       capture_output=True, text=True, timeout=10, check=True)
    else:
        # An offline ADB connection should not prevent recovery of this AVD.
        for pid in running_pids(emulator_path, avd):
            subprocess.run(["kill", "-TERM", str(pid)], check=True)
