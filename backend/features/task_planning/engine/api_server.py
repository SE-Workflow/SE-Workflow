"""Executable entry point for the standalone M5 API.

Run from the repository root:

    python 05taskplan_project/api_server.py

or after installation:

    spec2plan-api
"""

from taskplan_service.api import main

if __name__ == "__main__":
    main()
