"""The names of the app's two database roles (item 97, D-100).

Kept apart from `app/db/roles.py`, which reads the password rule from the
app's settings: the monthly restore test (`app/db/restore_check.py`, item 90)
needs only the name, and loading the app's settings would demand every key
the API holds, which that task is never given (D-206, decision C).
"""

APP_WRITER = "app_writer"
APP_LOGIN = "nicheconnect_app"
