"""Convenience launcher for the local workbench."""

if __name__ == "__main__":
    import sys
    from pathlib import Path

    from streamlit.web.cli import main

    sys.argv = ["streamlit", "run", str(Path(__file__).with_name("app.py")), *sys.argv[1:]]
    sys.exit(main())
