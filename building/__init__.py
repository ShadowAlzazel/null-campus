"""Every building is one class: Building, with the traits it inherits.

A trait is a guideline: hotel (rooms, seats, chat), profile (who runs it and where their work is). A building
follows the traits it inherits, and says so when it checks in with Null Colony. See docs/ANATOMY.md.
"""

__version__ = "0.1.0"

from building.base import Building  # noqa: E402
from building.profile import Profile  # noqa: E402

__all__ = ["Building", "Profile"]
