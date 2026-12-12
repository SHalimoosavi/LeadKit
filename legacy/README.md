# Legacy entry points

The former root-level `audit.py`, `demo.py`, and `pitch.py` scripts have been moved here and are retained only for compatibility with older instructions.

They are deprecated. Use the installed `leadkit` command instead:

- `leadkit audit`
- `leadkit demo`
- `leadkit pitch`

The archived files delegate to the package CLI; they are not maintained as separate implementations. Do not add network, credential, or outreach behavior to these wrappers.
