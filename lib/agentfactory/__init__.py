"""Agents Factory engine: the library behind ``cli/agentfactory.py``.

Every module here uses the Python standard library only. Command groups live in
their own modules and expose ``register(subparsers, common)``; ``cli.py`` loads
them lazily (SPEC section 9.2).
"""

__version__ = "0.2.0"
