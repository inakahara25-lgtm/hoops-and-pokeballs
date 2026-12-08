Hoops & Pokéballs

A live web app that matches any active NBA player to the Pokémon with the most similar stats.

Stack: FastAPI backend, nba_api for current-season stats, PokéAPI for Pokémon, a vanilla JS front end with an SVG radar chart.

How the matching works
Per-game NBA stats are mapped onto Pokémon's six base stats:
Pokémon stat	NBA stat
HP	Minutes
Attack	Points
Defense	Rebounds + blocks
Sp. Atk	3-pointers made
Sp. Def	Steals
Speed	Assists
Each stat becomes a percentile rank within its own group (players vs. Pokémon), so outliers don't skew things.
The server finds the Pokémon with the smallest Euclidean distance between the two six-number vectors.
API
GET /api/players?q=curry search active players
GET /api/match/{player_id} player stats plus the 5 closest Pokémon
GET /api/pokemon?q=pika search Pokémon
GET /api/pokemon-match/{pokemon_id} Pokémon stats plus the 5 closest active players
GET /api/meta season and last refresh
Run locally
pip install -r requirements.txt
uvicorn app:app --reload

Open http://localhost:8000. The first start downloads all 1,025 Pokémon (about a minute) and saves them to data/pokemon.json; commit that file so deployed copies start instantly. NBA stats refresh in the background at most once an hour, and the last good copy is saved to data/players_snapshot.json as a fallback.

Deploy (Render)

New Web Service, connect the repo, build command pip install -r requirements.txt, start command uvicorn app:app --host 0.0.0.0 --port $PORT.