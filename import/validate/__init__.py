"""Report data inconsistencies in the source folders without changing anything.

This package runs every validation of the source data in one pass. The checks
reuse the import pipeline's own code, so the findings match what the import would
do: header verification, taxonomy augmentation, a dry-run taxonomy import with
fake IDs, the location and person resolvers, the colocation of every event
location in the taxonomy, and the biography planner. The chronotopi table is
built the way cell 9 of ``chronotopi.ipynb`` builds it, except that the header row
is found by searching for ``event_label`` instead of using the notebook's ``skip``
table, and sheets without named columns are skipped with a warning instead of
being renamed.

The checks are read-only and offline. They do not log in, call the API, use a
geocoder, or write any file. They only report; fixes need a separate decision.

The implementation is split by concern, and ``cli`` runs the modules in order.
``report`` holds the findings, ``paths`` the folders, and ``rows`` the cell
helpers. ``files``, ``taxonomy_checks``, ``synonyms`` with ``synonym_readers``,
``places``, ``persons``, ``sheets``, ``values``, ``fields``, ``colocation``, and
``biographies`` each hold the checks of one kind of source.

Usage, from the ``import`` folder::

    ./.venv/bin/python -m validate          # up to 15 findings per list
    ./.venv/bin/python -m validate --all    # every finding

The exit status is 1 when at least one ERROR is reported. WARNING and INFO
findings do not change it.
"""

from validate.cli import main

__all__ = ["main"]
