# PySlice AI

A web-based tutor for learning Python list indexing and slicing.

## Requirements

- Python 3.10 or later (tested with Python 3.13)
- A web browser

## How to run (Windows PowerShell)

**1. Download the project**

```powershell
git clone https://github.com/rabisubedichettri/PysliceAi.git
cd PysliceAi
```

If you already have the project folder, open a terminal inside it instead.

**2. Create a virtual environment and install the packages**

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
```

**3. Start the app**

```powershell
.venv\Scripts\python app.py
```

**4. Open the app**

Go to <http://127.0.0.1:5000> in your browser, type any name and start learning.

To stop the app, press `Ctrl+C` in the terminal.

## macOS and Linux

Use the same steps with these commands:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python app.py
```

## Run with Docker

You need [Docker Desktop](https://www.docker.com/products/docker-desktop/), installed and running. You do not need Python.

```
docker build -t pyslice-ai .
docker run --rm --name pyslice -p 127.0.0.1:5000:5000 -v pyslice-data:/data pyslice-ai
```

Then open <http://127.0.0.1:5000>. To stop the app, press `Ctrl+C`, or run `docker stop pyslice` in another terminal.

Learner progress is kept in the `pyslice-data` volume. To clear it, stop the app and run `docker volume rm pyslice-data`.

## Run the tests (optional)

```powershell
.venv\Scripts\python -m pytest -q
```

You should see `47 passed`.

## Troubleshooting

| Problem | Solution |
|---|---|
| `python` is not recognised | Install Python from <https://www.python.org/downloads/> and tick "Add Python to PATH" |
| `No module named flask` or `owlready2` | Repeat step 2 |
| Port 5000 is already in use | Run `$env:PORT=5001`, start the app again and open <http://127.0.0.1:5001> |
| `pyslice.owl not found` | Run `.venv\Scripts\python ontology/build_ontology.py` |
| Docker cannot connect to the Docker API | Start Docker Desktop and wait until it is ready |
| You want to clear all learner progress (without Docker) | Stop the app and delete `pyslice.db` |
