#!/usr/bin/env python3
"""Add demo contacts and a group (for trying the app with --mock)."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from js8_direct.store import Store  # noqa: E402

s = Store()
s.add_contact("W1ABC", "Net control")
s.add_contact("N3DEF", "Home")
s.add_contact("KB2XYZ", "Shelter")
s.add_group("@MYTEAM")
print("demo contacts added")
