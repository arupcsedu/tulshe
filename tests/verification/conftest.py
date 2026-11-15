"""Make independent packet helpers importable when a single packet is run."""
from pathlib import Path
import sys

packet_root = str(Path(__file__).parent)
if packet_root not in sys.path:
    sys.path.insert(0, packet_root)
