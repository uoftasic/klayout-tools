"""python3 -m klayout_tools doctor [--pdk sky130A] [--magic] [--project DIR]: is this installation ready for the flow?"""

import sys

from .doctor import main

if __name__ == "__main__":
    args = sys.argv[1:]
    if not args or args[0] != "doctor":
        print(__doc__)
        sys.exit(2)
    sys.exit(main(args[1:]))
