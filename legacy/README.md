# Legacy standalone scripts

The former root-level `audit.py`, `pitch.py`, and `demo.py` entry points have been moved here and are retained only as historical reference for existing users.

They are deprecated and are not the supported application interface. Use the installable `leadkit` package and its CLI instead. The archived audit implementation is not maintained as a security boundary; do not use it for untrusted URLs or production lead processing. New security fixes belong in `src/leadkit/`.

The archived audit script no longer retries HTTPS with certificate verification disabled.
