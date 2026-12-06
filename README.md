# Haystack Photo Store

Lab 3 of **Distributed Processing (00304N)**, Alexandria National University, College of Computing, Cyber Security Program.

Doctor: Dr. Laurine Armeya  |  Teaching Assistant: Abd Elrahman AbouShmeila

| Team member | ID |
| --- | --- |
| Botamina Kamel Helmy GadAllah | 2305139 |
| Jerome Arsany Mansour Farah | 2305093 |

## What is this project?

A small distributed photo store, inspired by the Facebook "Haystack" paper. It has two object stores, each with its own in-memory cache:

- the **Photo Store**: keeps the picture bytes (files on disk + Redis cache),
- the **Directory**: keeps the metadata of each photo and where it is stored (MongoDB + Redis cache).

**NGINX** is the web proxy in front. All parts run on **two computers** that talk only over the network.

![Architecture](docs/architecture.png)

## Components and ports

| Component | Computer | Port | Job |
| --- | --- | --- | --- |
| NGINX web proxy | A (Windows 11) | 8080 | The only door for the browser |
| Front app (`app.py`) | A (Windows 11) | 5000 | Coordinates uploads, views and deletes. Listens on 127.0.0.1 only |
| Directory service | B (Kali Linux) | 5001 | Photo metadata API |
| Photo Store service | B (Kali Linux) | 5002 | Photo bytes API |
| MongoDB 4.4 | B | 27017 | Permanent storage of the Directory (127.0.0.1 only) |
| Redis 7 (directory cache) | B | 6379 | 32 MB, LRU, entries live 300 s (127.0.0.1 only) |
| Redis 7 (photo cache) | B | 6380 | 128 MB, LRU, entries live 600 s, photos up to 2 MB (127.0.0.1 only) |

## Repository layout

```
computer-a-windows/   app.py, nginx.conf, requirements.txt
computer-b-kali/      directory_service.py, storage_service.py, requirements.txt
docs/                 report (Word), architecture picture, screenshots
```

## How to run it

### 1. Computer B (Kali Linux)

Start the databases and caches in Docker (first time only):

```bash
sudo docker run -d --name haystack-mongo --restart unless-stopped -p 127.0.0.1:27017:27017 -v haystack_mongo_data:/data/db mongo:4.4
sudo docker run -d --name haystack-redis-dir --restart unless-stopped -p 127.0.0.1:6379:6379 redis:7 redis-server --maxmemory 32mb --maxmemory-policy allkeys-lru
sudo docker run -d --name haystack-redis-photo --restart unless-stopped -p 127.0.0.1:6380:6379 redis:7 redis-server --maxmemory 128mb --maxmemory-policy allkeys-lru
```

Create the Python environment (first time only):

```bash
mkdir -p ~/haystack && cd ~/haystack
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

Copy `directory_service.py` and `storage_service.py` into `~/haystack`, then start each one in its own terminal tab:

```bash
cd ~/haystack && source venv/bin/activate && python directory_service.py
cd ~/haystack && source venv/bin/activate && python storage_service.py
```

Read the address of Computer B with `ip -4 -br addr`.

### 2. Computer A (Windows 11)

In an **Anaconda Prompt** (use the Kali address you just read):

```bat
set KALI_IP=192.168.1.20
conda create -n haystack python=3.11 -y
conda activate haystack
pip install -r requirements.txt
cd C:\haystack_front
python app.py
```

Copy `nginx.conf` over `C:\nginx\conf\nginx.conf`, then in a normal Command Prompt:

```bat
cd C:\nginx
nginx -t
start nginx
```

### 3. Use it

Open **http://localhost:8080** in the browser, choose a picture and click Upload.

To stop: press Ctrl + C in each service window and run `nginx -s stop`.

## How we tested it

| What we proved | Evidence |
| --- | --- |
| The two computers have different addresses and talk over the network | `docs/screenshots/06` to `09` |
| The page works through the web proxy | `docs/screenshots/11` and `12` |
| The photo is stored on Computer B, not on Computer A | `docs/screenshots/13` and `14` |
| First load is a cache MISS, the second is a HIT | `docs/screenshots/15` to `18` |
| The Directory record is in MongoDB | `docs/screenshots/20` |
| The system survives a dead cache (BYPASS) and a dead Photo Store (503) | `docs/screenshots/21` and `22` |
| Delete removes the file and both cache entries | `docs/screenshots/23` |
| Only the right ports are open to the network | `docs/screenshots/24` and `25` |

The full explanation is in `docs/Lab3_Haystack_Report.docx`.

## Main design decisions

- The Directory and the Photo Store are separate: metadata is small and asked for often, photo bytes are big.
- Cache-aside with a lifetime: ask Redis first, then the real store, then save the answer in Redis.
- If a cache is down, the service still works from the real store (`BYPASS`).
- Every upload gets a new random UUID, so cached photos never go stale.
- Databases, caches and the front app listen on `127.0.0.1` only. Only the two service ports are open to Computer A.

## Limits

Every service is a single copy (no replication), traffic is plain HTTP without a login, and Flask's development server is used. These are described in the report.
