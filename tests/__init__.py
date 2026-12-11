import os
import sys

# Tests run from a plain checkout (no install needed): put src/ on the path.
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
