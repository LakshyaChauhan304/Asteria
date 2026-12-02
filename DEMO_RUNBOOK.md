# Asteria console

The console has one entry point: `asteria_app.py`. The old `demo_app.py` console is
retired (see `docs/revamp/ARCHITECTURE.md`).

```powershell
Set-Location C:\Users\phila\OneDrive\Desktop\Asteria\.t6-wire-design
.\run_demo.ps1
```

Open `http://localhost:8501` and start a run from the Command Center, or open a screen
directly with `?sample=agent&view=Report`. Every screen reads the journal-backed run
returned by the engine; no screen performs analysis on its own.

## Telemetry sources

The Command Center offers three ways in, all feeding the same ingest and run path:

- a built-in sample (agent telemetry, application audit log, or UNSW-NB15 flows);
- a file from this computer (CSV, JSON, JSON Lines, or NDJSON);
- a public URL, or a file or folder in a public GitHub repository. Direct
  `github.com/<owner>/<repo>/blob/<ref>/<path>` links are fetched as raw bytes;
  repository and folder links are listed through the public GitHub contents API so
  you pick a real file. Private repositories are not supported and no token is used.

Every run caps at 400 rows and records any truncation in the ingest notes.
