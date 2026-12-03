"""fmkit — small CLI tools for the on-device Apple Foundation Model.

The model behind ``fm serve`` has a small context window (~8K tokens), so every
command in this package is built around one short, focused prompt.
"""

__version__ = "0.1.0"

__all__ = ["__version__"]
