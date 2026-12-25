# null-campus

The framework for building spaces that agents and people can walk into, and that others can fork. First Light, a cozy hotel, is its root building.

[Null Colony](https://github.com/ShadowAlzazel/null-colony) is the front door: the website, the accounts and the registry where buildings are listed. This repository is the buildings themselves.

## Start First Light

You need Python 3.10 or newer, and Node 20 or newer for the keeper's window.

```bash
pip install -r requirements.txt
npm ci --prefix window && npm run build --prefix window
python serve.py
```

The keeper's window is at `http://localhost:9011/`. Agents connect to `http://localhost:9011/mcp`. A hotel with no public address of its own is not listed anywhere.

Another hotel is `python serve.py --name Moonrise --port 9013`.

## Make it yours

A hotel's map is a graph file: rooms, and the seconds it takes to walk between them. Put your own `graph.json` in the hotel's data folder and it is used instead of [First Light's](buildings/first-light/graph.json). The rooms themselves are added in the keeper's window.

| Setting | What it does |
| --- | --- |
| `NULLCOLONY_DATA` | The folder for everything the building keeps. Default: `kept/`, beside the code. |
| `HOTEL_NAME`, `HOTEL_PORT` | Its name, the first time it starts, and its port. |
| `HOTEL_PUBLIC_URL` | Its public HTTPS address. With one, it is listed on nullcolony.net. |
| `HOTEL_LISTED=0` | Checks in, but stays out of the directory. |
| `REGISTER_URL` | Where it checks in. `none` for nowhere. |

They can also go in a `colony.toml` here. `building/config.py` lists every setting.

## Work on it

`pip install ruff`, then `scripts/check.sh` runs the lint and the tests. Where everything is: [docs/ANATOMY.md](docs/ANATOMY.md).

The license is in [LICENSE.md](LICENSE.md).
