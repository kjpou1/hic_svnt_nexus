"""The instructions that models get, as text files. README.md beside this says which is which.

This only reads them. Which ones belong together, in which order and with which values is
decided by the component that uses them.
"""

from importlib.resources import files


def load_prompt(name: str) -> str:
    """Return the text of the file ``name``, such as ``routing/system``, without its last newline.

    Everything else reaches the model as it is in the file. Load it when a module is imported,
    so that a missing file stops Nexus and not a request.
    """
    text = files(__name__).joinpath(f"{name}.md").read_text(encoding="utf-8")
    return text.removesuffix("\n")
