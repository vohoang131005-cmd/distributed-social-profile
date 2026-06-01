# Distributed Social Media Profiles

## Project #81: Horizontal Object Fragmentation - Category 9

**Project ID & Category:** #81 - Horizontal Object Fragmentation - Category 9: Distributed Object Management  
**Student:** Võ Văn Hoàng  
**Student ID:** N23DCCN090  
**Course:** Distributed Database Systems

---

## 1. Project Overview

This project implements a distributed object management system for **Social Media Profiles**. The system stores `User` objects and horizontally fragments them by the `Region` attribute.

Each `User` object has the following schema:

| Attribute | Type | Meaning |
|---|---|---|
| `oid` | UUID string | Global Object Identifier, immutable during the object lifetime |
| `username` | string | User account name |
| `bio` | string | User biography/profile text |
| `region` | enum: `NA`, `EU`, `ASIA` | Current region of the user |
| `interests` | list/string array | User interests |

Main requirement:

> A client can retrieve a `User` object by `OID` without knowing which regional site currently stores that user. When a user moves to another region, the `OID` must remain unchanged.

---

## 2. Distributed Database Concepts Used

| Concept | How it is implemented |
|---|---|
| Horizontal object fragmentation | Users are split by `region`: `NA`, `EU`, `ASIA` |
| Object identity invariance | Each user receives one UUID-based `OID`; the `OID` is never changed |
| Location transparency | The client/UI only uses `OID`; it does not need to know the physical node |
| Directory-based object lookup | Directory Server maps `OID -> Region` |
| Object migration | When a user moves region, object state is copied to the new node and Directory is updated |
| Network awareness | Query needs Directory lookup + Regional Node fetch through HTTP/REST |
| Serialization/Rehydration | User objects are stored as JSON and rehydrated as Python objects/dicts when queried |
| Garbage collection | After successful move, the old inactive copy is deleted from the old node |
| Failure handling | Node failures are reported clearly; old copy is not deleted if target node is down |

---

## 3. System Architecture

The system contains one Directory Server, three Regional Nodes, a terminal client, and a web Demo UI.

| Component | Port | Responsibility |
|---|---:|---|
| Directory Server | 5000 | Stores global mapping `OID -> Region` |
| Node NA | 5001 | Stores users whose current region is `NA` |
| Node EU | 5002 | Stores users whose current region is `EU`; used as Node B in the main failure proof |
| Node ASIA | 5003 | Stores users whose current region is `ASIA` |
| Demo UI | 8000 | Web interface for query, move, kill/restart node, and failure proof |

```text
Client / Demo UI
      |
      | 1. lookup(OID)
      v
Directory Server : OID -> Region
      |
      | 2. fetch object from correct node
      v
Node NA / Node EU / Node ASIA
```

---

## 4. Fragmentation Strategy

The global collection `Users` is horizontally fragmented by the `Region` attribute:

```text
F_NA   = σ Region = 'NA'   (Users)
F_EU   = σ Region = 'EU'   (Users)
F_ASIA = σ Region = 'ASIA' (Users)
```

The fragmentation satisfies:

| Property | Explanation |
|---|---|
| Completeness | Every generated user belongs to exactly one regional fragment |
| Disjointness | A user is stored in only one regional node at a time |
| Reconstructability | The global user collection can be reconstructed by unioning `NA`, `EU`, and `ASIA` fragments |

---

## 5. Technology Stack

| Technology | Purpose |
|---|---|
| Python 3.10+ | Main programming language |
| Flask | REST API for Directory Server, Regional Nodes, and Demo UI |
| requests | HTTP communication from `client.py` and `demo_ui.py` backend |
| Faker | Fake social profile data generation |
| UUID | Global Object Identifier generation |
| JSON | Local persistent storage for each simulated site |

---

## 6. Folder Structure

```text
distributed-social-profile/
│
├── directory_server.py       # Directory Server: OID -> Region mapping
├── regional_node.py          # Regional Node program used by NA, EU, and ASIA
├── generate_data.py          # Generates sample users and fragments them by region
├── demo_ui.py                # Recommended web UI for final demo video
├── client.py                 # Backup terminal client: query, move, failure demo
├── requirements.txt          # Required Python libraries
├── README.md                 # Project running instructions
│
└── data/                     # Generated after running generate_data.py
    ├── directory.json        # Global mapping: OID -> Region
    ├── node_NA.json          # Users in NA fragment
    ├── node_EU.json          # Users in EU fragment
    └── node_ASIA.json        # Users in ASIA fragment
```

---

## 7. Installation

### Requirements

- Python 3.10 or newer
- pip
- 5 terminals or 5 command prompt windows

### Install dependencies

```bash
pip install -r requirements.txt
```

If `requirements.txt` is missing, create it with:

```txt
Flask
requests
Faker
```

---

## 8. How to Run the System

Run all commands in the project folder.

### Step 1: Generate sample data

```bash
python generate_data.py
```

Expected result:

```text
Generated 300 users
- NA: 100 users
- EU: 100 users
- ASIA: 100 users
```

This creates:

```text
data/directory.json
data/node_NA.json
data/node_EU.json
data/node_ASIA.json
```

### Step 2: Start the Directory Server

Terminal 1:

```bash
python directory_server.py
```

Expected URL:

```text
http://127.0.0.1:5000/health
```

### Step 3: Start the Regional Nodes

Terminal 2:

```bash
python regional_node.py NA 5001
```

Terminal 3:

```bash
python regional_node.py EU 5002
```

Terminal 4:

```bash
python regional_node.py ASIA 5003
```

### Step 4: Run the Demo UI - recommended for final video

Terminal 5:

```bash
python demo_ui.py
```

Open browser:

```text
http://127.0.0.1:8000
```

The Demo UI supports:

| Feature | Purpose |
|---|---|
| System Health | Show Directory, NA, EU, ASIA as ALIVE/DOWN |
| Directory Mapping Preview | Show sample `OID -> Region` mappings |
| Query User by OID | Retrieve User object using only OID |
| Move User to Another Region | Move object while keeping the same OID |
| Kill Selected Node | Simulate Regional Node failure |
| Restart Selected Node | Restart a killed node |
| Generate 300 Users | Recreate data if `directory.json` is empty |

### Optional: run the terminal client backup

`client.py` is kept as a backup terminal client. The final video should use `demo_ui.py` because it is easier to view and explain.

```bash
python client.py
```

---

## 9. API Endpoints

### Directory Server - Port 5000

| Method | Endpoint | Description |
|---|---|---|
| GET | `/health` | Check whether Directory Server is alive |
| GET | `/lookup/<oid>` | Find the current region of an OID |
| GET | `/all` | Return all `OID -> Region` mappings |
| POST | `/register` | Register a new OID and region |
| PUT | `/update` | Update the current region of an OID |

### Regional Nodes - Ports 5001, 5002, 5003

| Method | Endpoint | Description |
|---|---|---|
| GET | `/health` | Check whether the node is alive |
| GET | `/user/<oid>` | Get a user object from the current regional node |
| POST | `/user` | Create or receive a moved user object |
| DELETE | `/user/<oid>` | Delete a user object from the current regional node |

---

## 10. Main Features

### 10.1. Query User by OID

The user only provides an `OID`. The system performs:

```text
Client/Demo UI -> Directory Server: lookup(OID)
Directory Server -> Client/Demo UI: Region
Client/Demo UI -> Regional Node: get user by OID
Regional Node -> Client/Demo UI: User object
```

This proves **location transparency** because the client does not need to know where the object is physically stored.

### 10.2. Move User Between Regions

When moving a user from one region to another, the system keeps the same `OID`.

Safe order:

```text
1. Lookup current region by OID
2. Fetch user object from old region
3. Insert the same object into the new region with the same OID
4. Update Directory Server: OID -> new region
5. Delete the old copy from the old region
```

If the target node is down, the insert step fails and the old copy is not deleted.

### 10.3. Failure Handling

| Failure scenario | Expected result |
|---|---|
| Kill Node B / EU while querying a user in EU | UI/client retries and reports that EU is unavailable; system does not crash |
| Restart Node EU | Query works again using the same OID |
| Target node down during move | Insert into new node fails; Directory is not updated; old copy remains in old region |
| Directory inconsistency | Client may call the wrong node, proving the importance of correct OID mapping |
| JSON file failure | Shows the limitation of file-based storage and the need for backup/recovery |

---

## 11. Final Video Proof Script - Demo UI

https://drive.google.com/drive/folders/1b3EslPuIPdATtPhCZcRrSOGvladfWW7O?usp=sharing

### Part 1: Start all services

Show these running services:

```text
Terminal 1: Directory Server - port 5000
Terminal 2: Node NA - port 5001
Terminal 3: Node EU - port 5002
Terminal 4: Node ASIA - port 5003
Terminal 5: Demo UI - port 8000
```

### Part 2: System Health

Open:

```text
http://127.0.0.1:8000
```

Click **Refresh** and show:

```text
Directory: ALIVE
NA: ALIVE
EU: ALIVE
ASIA: ALIVE
```

### Part 3: Normal query by OID

1. In **Query User by OID**, choose an OID.
2. Click **Query User**.
3. Show Execution Steps: `Client receives OID -> Directory mapping -> Regional Node returned object`.
4. Explain that the client only needs OID.

### Part 4: Move user and prove OID invariance

1. In **Move User to Another Region**, choose an OID.
2. Read the current region shown by Directory.
3. Choose a different target region.
4. Click **Move User**.
5. Show that the same OID appears after move.

### Part 5: Kill Node B / EU failure proof

1. Choose Node EU in the failure section.
2. Click **Kill Selected Node**.
3. Click **Refresh** and show EU becomes `DOWN`.
4. Query an OID located in EU.
5. Show controlled error instead of crash.
6. Click **Restart Selected Node** and show EU becomes `ALIVE` again.

### Part 6: Target node down during move

1. Select a user currently in NA.
2. Kill Node EU.
3. Try to move the NA user to EU.
4. Show that move fails because target node is down.
5. Explain that old copy remains in NA and Directory is not updated.

---

## 12. Success Metrics

| Metric | Measurement |
|---|---|
| Lookup time | Time from client request to returned user object |
| Move time | Time for copying object, updating Directory, and deleting old copy |
| Correctness after move | Querying the same OID after move must return the same user identity |
| Failure behavior | UI/client must not crash when a Regional Node is killed |

Expected correctness result:

```text
OID before move == OID after move
```

---

## 13. Known Limitations

| Limitation | Explanation |
|---|---|
| Centralized Directory Server | Directory is a single point of failure |
| JSON storage | Suitable for simulation, not for high concurrency or large-scale production data |
| No full 2PC | Move is a safe demo-level migration flow, not a complete distributed transaction protocol |
| No replication | Each user has one active copy; if the node is down, that user is temporarily unavailable |
| No authentication | APIs are open for demonstration purposes |

Future improvements:

- Replicate Directory Server.
- Replace JSON files with SQLite/PostgreSQL/MongoDB.
- Add logging/recovery.
- Implement a real distributed commit protocol such as 2PC.
- Add authentication and access control.

---

## 14. References

- Özsu, M. T., & Valduriez, P. (2020). *Principles of Distributed Database Systems* (4th ed.). Springer.
- Relevant theory: object identity, logical OID, horizontal fragmentation, location transparency, network cost, serialization/rehydration, garbage collection, and failure handling.

---


## 15. Contact

**Student:** Võ Văn Hoàng  
**Student ID:** N23DCCN090  
**Course:** Distributed Database Systems  
**Lecturer:** Lê Hà Thanh
