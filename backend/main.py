# -*- coding: utf-8 -*-
"""色牢度染厂台 Falcon entry."""
from __future__ import annotations

import os
from waitress import serve

from app_factory import create_app
from seed import seed_data

seed_data()
PORT = int(os.environ.get("DYEFAST_PORT", "13400"))


def main() -> None:
    app = create_app()
    serve(app, host="0.0.0.0", port=PORT, threads=4)


if __name__ == "__main__":
    main()
