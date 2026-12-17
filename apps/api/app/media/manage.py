"""Local operator tools for source inspection and revocation."""

import argparse
import os
from uuid import UUID

from sqlalchemy.orm import sessionmaker

from ..db.models import MediaAsset
from ..db.session import engine_for, transaction
from .models import MediaSource
from .storage import LocalStorage


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("inspect", "revoke"))
    parser.add_argument("source_id", type=UUID)
    args = parser.parse_args()
    engine = engine_for(os.environ["STREAMX_DATABASE_URL"])
    try:
        with transaction(sessionmaker(engine)) as db:
            source = db.get(MediaSource, args.source_id, with_for_update=True)
            if source is None:
                raise ValueError("Unknown media source")
            if args.command == "revoke":
                source.enabled = False
                source.rights = "revoked"
                print("Source rights revoked.")
            else:
                print(
                    source.kind,
                    source.provider,
                    source.rights,
                    "enabled" if source.enabled else "disabled",
                )
                asset = db.get(MediaAsset, source.asset_id) if source.asset_id else None
                if asset and asset.storage_key:
                    print("Bytes:", LocalStorage.configured().size(asset.storage_key))
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
