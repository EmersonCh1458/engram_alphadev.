"""Engram: node-native agent memory.

Two design rules carried through the whole package:

1. Every derived memory (claim, lesson, experience card) points back to an
   immutable episode; a node that cannot quote evidence stays a draft.
2. Persona is an instruction-channel object with its own store and trust
   level. It is never writable by the same path as experience, and a
   roleplay overlay may only decorate voice/framing -- never values,
   boundaries or working style.
"""

__version__ = "0.2.1"
