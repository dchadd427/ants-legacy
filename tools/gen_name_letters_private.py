"""Where the table of the letters of a name has its home: the hub's module (docs/HUB_NICKNAMES.md, "The letters"). tools/gen_name_letters.py reads the table from here when this file is there.

alphabets(root)   {alphabet name: ((first, last), ...)} of the table in the checkout `root`, or None when that checkout has no such module (then the generator reads the game's table back)
"""
import os
import sys


def alphabets(root):
    if not os.path.isfile(os.path.join(root, "hub", "name_letters.py")):
        return None
    sys.path.insert(0, root)
    try:
        for name in [n for n in sys.modules if n == "hub" or n.startswith("hub.")]:
            del sys.modules[name]
        from hub import name_letters
        return name_letters.ALPHABETS
    finally:
        sys.path.remove(root)
