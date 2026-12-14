import json
import sys
from pathlib import Path

from app.main import create_app


def main() -> None:
    target = Path(sys.argv[1])
    target.write_text(json.dumps(create_app().openapi(), ensure_ascii=False, indent=2) + "\n")


if __name__ == "__main__":
    main()
