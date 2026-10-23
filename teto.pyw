"""teto.pyw - double-click to start Teto (no console window). See teto_launcher.py; shortcuts: tools/make_teto_shortcut.py"""
import sys

import teto_launcher

sys.exit(teto_launcher.main(sys.argv[1:]))
