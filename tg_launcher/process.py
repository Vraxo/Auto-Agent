import csv
import io
import subprocess


def get_pids(executable: str) -> set[int]:
    """Return the PIDs of all running processes for `executable` (e.g. 'Telegram.exe')."""
    try:
        output = subprocess.check_output(
            ["tasklist", "/FI", f"IMAGENAME eq {executable}", "/FO", "CSV", "/NH"],
            stderr=subprocess.DEVNULL,
            text=True,
        )
    except (subprocess.CalledProcessError, FileNotFoundError):
        return set()

    pids: set[int] = set()
    for row in csv.reader(io.StringIO(output)):
        if len(row) >= 2 and row[0].lower() == executable.lower():
            try:
                pids.add(int(row[1]))
            except ValueError:
                pass
    return pids


def is_running(executable: str) -> bool:
    return bool(get_pids(executable))