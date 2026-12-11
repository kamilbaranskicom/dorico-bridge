"""dorico-bridge: read, analyse and edit Dorico projects and drive a running Dorico. Unofficial."""
__version__ = "0.4.0"
from .dtn import Doc
from .model import Project, pitch_name, pitch_from_name
