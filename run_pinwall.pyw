# Double-click (or `pythonw run_pinwall.pyw`) to start Pinwall from source without a console.
# PyInstaller also uses this file as the entry point for Pinwall.exe.
import sys

from pinwall.__main__ import main

sys.exit(main())
