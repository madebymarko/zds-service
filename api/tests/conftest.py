"""Shared by every test.

``Settings`` also reads the developer's real ``.env``, which may be set to send
real email. The environment wins over that file, so no test can.
"""

import os

os.environ["EMAIL_DRIVER"] = "console"
