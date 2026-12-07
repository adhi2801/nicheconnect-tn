"""The name of DBOS's own schema in the database (D-060).

Kept apart from `app/core/jobs.py`, which imports every module's jobs to
register them: the release step (`app/db/prepare.py`) and the monthly restore
test (`app/db/restore_check.py`) need only the name, and importing the job
registry would load the whole app for one string (item 90's review, finding 16).
"""

DBOS_SCHEMA = "dbos"
