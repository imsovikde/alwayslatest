"""AlwaysLatest build engine.

A thin layer that sits above the inherited ``src`` package and answers one
question before anything is downloaded or patched:

    what is the newest version of this app that exists *and* can actually
    be patched right now?

Every other module in this package exists to make that answer inspectable.
"""

__version__ = "1.0.0"
