"""Executable entry point for the standalone M5 API.

Run from the repository root:

    python backend/features/task_planning/engine/api_server.py

or after installation:

    spec2plan-api
"""

from taskplan_service.api import main

if __name__ == "__main__":
    main()
