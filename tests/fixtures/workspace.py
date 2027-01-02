"""A workspace for one runtime of a test. Without one, a runtime stores nothing."""

import tempfile
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path

from hic_svnt_nexus.core.workspace import OwnedWorkspace, claim_workspace, open_workspace


@contextmanager
def owning(storage: Path = Path("data")) -> Generator[OwnedWorkspace]:
    """Own a new workspace, but keep its files in a folder that the test can name beforehand."""
    with tempfile.TemporaryDirectory() as folder:
        checkout = Path(folder) / "checkout"
        checkout.mkdir()
        workspace = open_workspace(checkout, Path(folder) / "workspaces", is_temporary=True)
        with claim_workspace(workspace) as owned:
            owned.storage = storage
            yield owned
