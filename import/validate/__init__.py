"""Report data inconsistencies in the source folders without changing anything.

This package runs every validation of the source data in one pass. The checks
reuse the import pipeline's own code, so the findings match what the import would
do: header verification, taxonomy augmentation, a dry-run taxonomy import with
fake IDs, the location and person resolvers, one placement check for every
place name that events or the location rebuild use, and the biography planner.
The chronotopi table is
built the way cell 9 of ``chronotopi.ipynb`` builds it, except that the header row
is found by searching for ``event_label`` instead of using the notebook's ``skip``
table, and sheets without named columns are skipped with a warning instead of
being renamed.

The checks are read-only and offline. They do not log in, call the API, use a
geocoder, or write any file. They only report; fixes need a separate decision.

The implementation is split by concern, and ``cli`` runs the modules in order.
``report`` holds the findings and the statistics, ``paths`` the folders, and
``rows`` the cell helpers. ``files``, ``taxonomy_checks``, ``synonyms`` with
``synonym_readers``, ``places`` with ``colocation``, ``persons``, ``sheets``,
``values``, ``fields``, ``family``, and ``biographies`` each hold the checks of one kind of
source.

Every finding is a block with a stable code, the offending value, where it is
(file, sheet, row, and column, or the JSON line), and every use of the value.
Counts are not findings: the report ends with a ``Validated data`` block and a
summary of errors and warnings.

Usage, from the ``import`` folder::

    ./.venv/bin/python -m validate          # up to 15 findings per list
    ./.venv/bin/python -m validate --all    # every finding

The exit status is 1 when at least one ERROR is reported. WARNING findings do not
change it.
"""

from validate.cli import main

__all__ = ["main"]
