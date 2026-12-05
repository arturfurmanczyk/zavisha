# Profile: Python

What to check in a Python codebase. Read only files the inventory points to; never open a file listed under
`excluded` (for example `.env`, `secrets.*`, `credentials*`).

- **Packages and layout.** `pyproject.toml` (`[project]`, `[tool.*]`), `setup.py`, `setup.cfg` or
  `requirements*.txt` show the distribution name, the Python constraint and the declared dependencies. A source
  directory with `__init__.py` is a package; note the top-level ones as modules and their imports of each other as
  dependencies.
- **Entry points.** `[project.scripts]`, `[project.entry-points]`, `console_scripts`, a `__main__.py`, a
  `manage.py`, a WSGI or ASGI module (`app`, `application`) and `if __name__ == "__main__"` blocks. Each entry
  point is something a person or a server starts; list it with its file and line.
- **ORM and migrations.** Look for model definitions (SQLAlchemy, Django models, Peewee, SQLModel and similar),
  the migration directory (`alembic/`, `migrations/`) and the connection setup. Tables defined by models are data
  stores; a migration history shows how the schema changed.
- **Background work.** Task queues and schedulers (Celery, RQ, Dramatiq, APScheduler, cron-like scripts, a
  `while True` worker). Note the broker, the task names and what each task writes or calls.
- **Configuration.** Settings read from environment variables (`os.environ`, `os.getenv`, a settings class). List
  the variable names only; never a value. A `.env` file is excluded: name it as present and do not open it.
- **Integrations.** HTTP clients (`requests`, `httpx`, `aiohttp`), SDKs of external services, message clients,
  and outbound URLs written in code. Each is an integration candidate with the line that shows it.
- **Tests and tooling.** The test directory, the test runner and any lint or type configuration. Their absence
  is a tech-debt candidate only when the code shows it (for example no test directory at all).
