"""Firmware limits of the MiixKey v2.

Values were determined from the public MiixKey documentation and the published
macOS 0.9.4 source (used as a reference only, no code was copied). All string
limits are UTF-8 byte counts, not characters.
"""

# USB identity
VENDOR_ID = 0x303A
# 0x837e and 0x0031 are recognised by the vendor app; 0x0030 is named in the
# vendor's Windows time-sync script.
PRODUCT_IDS = frozenset({0x837E, 0x0031, 0x0030})
PRODUCT_NAMES = frozenset({"miixkey", "miixkeymsc"})
MANUFACTURER = "miixpro"

# Storage layout
CONFIG_FILE_NAME = "MiixKeyConfig.txt"
SCRIPT_DIR_NAME = "Ducky"
WALLPAPER_FILE_NAME = "wallpaper.bin"
TEMP_CSV_NAME = "temp.csv"                 # entries created on the device ("New" → Save Temp), plaintext!
# Firmware ≥ 1.3.0 modes: independent databases/passwords/PINs. Never touched as "the" database.
# display names (English source texts – translate with i18n._ where shown)
MODE_DATABASES = {"emg.kdbx": "Emergency mode", "drs.kdbx": "Duress mode"}
CONFIG_PASSWORD_PREFIX = "Kdbx文件密码(Kdbx file password):"
MAX_CONFIG_BYTES = 64 * 1024

# Time sync (USB NCM network)
DEVICE_IP = "172.16.8.1"
TIME_SYNC_PORT = 22
DEVICE_SUBNET_PREFIX = "172.16.8."

# KDBX database
MAX_ENTRIES_PER_GROUP = 1024
MAX_TOTAL_ENTRIES = 3000
MAX_CHILD_GROUPS_PER_GROUP = 128
MAX_VALUES_PER_ENTRY = 32
MAX_FILE_BYTES = 4 * 1024 * 1024
MAX_TITLE_BYTES = 95
MAX_USERNAME_BYTES = 95
MAX_URL_BYTES = 127
MAX_PASSWORD_BYTES = 127
MAX_MASTER_PASSWORD_BYTES = 127
DEFAULT_AES_KDF_ROUNDS = 100_000
MIN_AES_KDF_ROUNDS = 10_000
MAX_AES_KDF_ROUNDS = 100_000

# Scripts (Ducky)
MAX_SCRIPT_BYTES = 256 * 1024
