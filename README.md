# Multi-Agent Web Search Assistant

A terminal app that answers questions using live web results. A search agent queries Serper.dev, a fetch agent downloads and cleans the pages, and an answer agent writes an answer that cites only the fetched text.

## Setup (Windows PowerShell)

```powershell
py -3.14 -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env     # then put your keys into .env
python config.py           # checks that the keys are loaded
```

## Use it

```powershell
python -m web.app          # web interface: open http://127.0.0.1:8000 (shows every agent's work live)
python cli.py "question"   # terminal interface
python -m eval.run_eval    # run the evaluation questions, then: python -m eval.score <batch_id>
python -m eval.run_eval --max-rounds 1   # same, with the critic turned off (for comparison)
```

See `WRITEUP.md` for the project report (updated every session) and `DECISIONS.md` for the design log.
