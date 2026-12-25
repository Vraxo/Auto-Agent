import os

# PIN can be overridden without editing code: set TG_PASSCODE in the environment.
PASSCODE = os.environ.get("TG_PASSCODE", "1212")

DEBUG_UIA = os.environ.get("TG_DEBUG") == "1"

# Per-user Start Menu Programs folder:
# C:\Users\<user>\AppData\Roaming\Microsoft\Windows\Start Menu\Programs
START_MENU_PROGRAMS = os.path.join(
    os.environ.get("APPDATA", ""),
    "Microsoft", "Windows", "Start Menu", "Programs",
)