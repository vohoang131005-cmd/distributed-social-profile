# Distributed Social Media Profiles

## Project #81: Horizontal Object Fragmentation - Category 9

**Project ID & Category:** #81 - Horizontal Object Fragmentation - Category 9: Distributed Object Management  
**Student:** Võ Văn Hoàng  
**Student ID:** N23DCCN090  
**Course:** Distributed Database Systems  
**Lecturer:** Lê Hà Thanh  

---

## 1. Project Overview

This project implements a distributed object management system for **Social Media Profiles**. The system stores `User` objects and horizontally fragments them by the `region` attribute.

Each `User` object has the following schema:

| Attribute | Type | Meaning |
|---|---|---|
| `oid` | UUID string | Global Object Identifier, immutable during the object lifetime |
| `username` | string | User account name |
| `bio` | string | User biography/profile text |
| `region` | enum: `NA`, `EU`, `ASIA` | Current region of the user |
| `interests` | JSON array | User interests |

Main requirement:

> A client can retrieve a `User` object by `OID` without knowing which regional site currently stores that user. When a user moves to another region, the `OID` remains unchanged.

---

## 2. Distributed Database Concepts Used

| Concept | Implementation in this project |
|---|---|
| Horizontal object fragmentation | Users are split into regional database servers by `region`: `NA`, `EU`, `ASIA` |
| Object identity invariance | Each user has one global UUID-based `OID`; the `OID` is not changed during move |
| Location transparency | The client/UI only provides `OID`; it does not need to know the physical node |
| Directory-based lookup | Directory Server stores and returns mapping `OID -> Region` |
| Directory replica/fallback | Directory Server runs on ports `5000`, `5010`, `5020`; if `5000` fails, client falls back to `5010` or `5020` |
| Object migration | User object is copied to the new node, Directory is updated, then the old copy is deleted |
| Duplicate OID protection | Manual creation checks Directory before inserting a new object |
| Failure handling | Node/Directory failures are reported clearly; UI/client does not crash |
| Multi-server storage simulation | Four MySQL containers simulate four database servers on different ports |

---

## 3. Current System Architecture

The current version uses **multiple MySQL database servers** through Docker containers and **multiple Directory Server replicas**.

### 3.1. Flask services

| Component | Port | Responsibility |
|---|---:|---|
| Directory Server replica 1 | `5000` | First Directory endpoint attempted by client/UI |
| Directory Server replica 2 | `5010` | Fallback Directory endpoint |
| Directory Server replica 3 | `5020` | Fallback Directory endpoint |
| Node NA | `5001` | Stores user objects whose current region is `NA` |
| Node EU | `5002` | Stores user objects whose current region is `EU` |
| Node ASIA | `5003` | Stores user objects whose current region is `ASIA` |
| Demo UI | `8000` | Web interface for query, move, create, kill/restart, and failure proof |

### 3.2. MySQL database servers

| MySQL container | Host port | Database | Table | Purpose |
|---|---:|---|---|---|
| `mysql_directory` | `3310` | `directory_db` | `directory` | Stores global mapping `OID -> Region` |
| `mysql_na` | `3311` | `node_na_db` | `users` | Stores NA user objects |
| `mysql_eu` | `3312` | `node_eu_db` | `users` | Stores EU user objects |
| `mysql_asia` | `3313` | `node_asia_db` | `users` | Stores ASIA user objects |

### 3.3. High-level query flow

```text
Client / Demo UI
      |
      | 1. lookup(OID)
      v
Directory Server Replica 5000 / 5010 / 5020
      |
      | 2. returns Region
      v
Node NA / Node EU / Node ASIA
      |
      | 3. returns User object
      v
Client / Demo UI
```

### 3.4. Directory fallback flow

```text
Try Directory 5000
      |
      | if unavailable
      v
Try Directory 5010
      |
      | if unavailable
      v
Try Directory 5020
      |
      | if all unavailable
      v
Return clear error
```

Important note:

```text
Directory Server 5000/5010/5020 are Flask service replicas.
Directory MySQL DB 3310 is the database used by all Directory replicas.
```

If only `Directory 5000` is killed, the system can still query/move users through `5010` or `5020`.  
If MySQL Directory DB port `3310` is down, then all Directory replicas cannot read the mapping table.

---

## 4. Fragmentation Strategy

The global user collection is horizontally fragmented by the `region` attribute:

```text
F_NA   = σ region = 'NA'   (Users)
F_EU   = σ region = 'EU'   (Users)
F_ASIA = σ region = 'ASIA' (Users)
```

| Property | Explanation |
|---|---|
| Completeness | Every user belongs to one regional fragment |
| Disjointness | Each user has one active copy in exactly one regional node |
| Reconstructability | The global collection can be reconstructed by unioning `node_na_db.users`, `node_eu_db.users`, and `node_asia_db.users` |
| Location transparency | The client retrieves users by `OID` through Directory lookup |

---

## 5. Technology Stack

| Technology | Purpose |
|---|---|
| Python 3.10+ | Main programming language |
| Flask | REST APIs for Directory Servers, Regional Nodes, and Demo UI |
| requests | HTTP communication between client/UI and services |
| Faker | Fake social profile data generation |
| UUID | Global OID generation |
| MySQL 8.0 | Persistent storage |
| Docker Compose | Runs four MySQL containers as separate database servers |
| mysql-connector-python | Python connector for MySQL |

---

## 6. Database Design

### 6.1. Directory database server - port 3310

Database:

```sql
directory_db
```

Table:

```sql
CREATE TABLE directory (
    oid VARCHAR(36) PRIMARY KEY,
    region ENUM('NA', 'EU', 'ASIA') NOT NULL,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
);
```

### 6.2. Regional database servers - ports 3311, 3312, 3313

Each regional database has the same table structure:

```sql
CREATE TABLE users (
    oid VARCHAR(36) PRIMARY KEY,
    username VARCHAR(100) NOT NULL,
    bio TEXT,
    region ENUM('NA', 'EU', 'ASIA') NOT NULL,
    interests JSON,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
);
```

| Region | MySQL port | Database | Table |
|---|---:|---|---|
| NA | `3311` | `node_na_db` | `users` |
| EU | `3312` | `node_eu_db` | `users` |
| ASIA | `3313` | `node_asia_db` | `users` |

---

## 7. Folder Structure

```text
distributed-social-profile/
│
├── db.py                         # Multi-MySQL connection helper
├── docker-compose.yml            # Four MySQL containers: directory, NA, EU, ASIA
├── directory_server.py           # Directory Server replica: OID -> Region
├── regional_node.py              # Regional Node server for NA/EU/ASIA
├── generate_data.py              # Generates 300 users and inserts into distributed MySQL servers
├── demo_ui.py                    # Recommended web UI for demo
├── client.py                     # Backup terminal client
├── requirements.txt              # Python dependencies
├── README.md                     # Project documentation
├── sql/                          # Optional SQL scripts for each DB server
│   ├── 01_directory_db_3310.sql
│   ├── 02_node_na_db_3311.sql
│   ├── 03_node_eu_db_3312.sql
│   ├── 04_node_asia_db_3313.sql
│   └── schema_multi_mysql_servers.sql
└── .gitignore
```

This version no longer depends on local JSON files such as `directory.json` or `node_NA.json`.

---

## 8. Installation

### 8.1. Requirements

- Python 3.10 or newer
- pip
- Docker Desktop
- MySQL Workbench, optional but recommended
- PyCharm or PowerShell terminals

### 8.2. Install Python dependencies

Recommended command:

```powershell
.\.venv\Scripts\python.exe -m pip install Flask requests Faker mysql-connector-python
```

Or:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Recommended `requirements.txt`:

```txt
Flask==2.3.3
requests==2.31.0
Faker==20.1.0
mysql-connector-python==8.4.0
```

---

## 9. Docker MySQL Setup

### 9.1. Start MySQL containers

Run in the project folder:

```powershell
docker compose up -d
```

Check containers:

```powershell
docker ps
```

Expected containers:

```text
mysql_directory   3310->3306
mysql_na          3311->3306
mysql_eu          3312->3306
mysql_asia        3313->3306
```

### 9.2. Check database ports

```powershell
netstat -ano | findstr :3310
netstat -ano | findstr :3311
netstat -ano | findstr :3312
netstat -ano | findstr :3313
```

All four ports should be `LISTENING`.


## 10. Data Generation and Data Verification

### 10.1. Generate sample data

```powershell
.\.venv\Scripts\python.exe generate_data.py
```

Expected result:

```text
Generated 300 users into distributed MySQL servers
- NA: 100 users
- EU: 100 users
- ASIA: 100 users
```

This inserts:

```text
directory_db.directory = 300 rows
node_na_db.users       = 100 rows
node_eu_db.users       = 100 rows
node_asia_db.users     = 100 rows
```

### 10.2. Verify generated data

After running `generate_data.py`, verify the row counts in MySQL Workbench or through SQL.

Directory database, port `3310`:

```sql
USE directory_db;

SELECT COUNT(*) AS total_directory
FROM directory;

SELECT region, COUNT(*) AS total
FROM directory
GROUP BY region;
```

Expected result:

```text
total_directory = 300

NA    100
EU    100
ASIA  100
```

Regional database servers:

```sql
-- Port 3311
USE node_na_db;
SELECT COUNT(*) AS total_na FROM users;

-- Port 3312
USE node_eu_db;
SELECT COUNT(*) AS total_eu FROM users;

-- Port 3313
USE node_asia_db;
SELECT COUNT(*) AS total_asia FROM users;
```

Expected result:

```text
node_na_db.users    = 100
node_eu_db.users    = 100
node_asia_db.users  = 100
```

If the Directory mapping and node data become inconsistent during testing, regenerate the sample data:

```powershell
.\.venv\Scripts\python.exe generate_data.py
```

Then refresh the Demo UI with `Ctrl + F5`.

---

## 11. How to Run the System

Run each service in a separate PowerShell window or separate PyCharm Run configuration.

### 11.1. Directory replicas

```powershell
.\.venv\Scripts\python.exe directory_server.py 5000
```

```powershell
.\.venv\Scripts\python.exe directory_server.py 5010
```

```powershell
.\.venv\Scripts\python.exe directory_server.py 5020
```

### 11.2. Regional nodes

```powershell
.\.venv\Scripts\python.exe regional_node.py NA 5001
```

```powershell
.\.venv\Scripts\python.exe regional_node.py EU 5002
```

```powershell
.\.venv\Scripts\python.exe regional_node.py ASIA 5003
```

### 11.3. Demo UI

```powershell
.\.venv\Scripts\python.exe demo_ui.py
```

Open browser:

```text
http://127.0.0.1:8000
```

Then press:

```text
Ctrl + F5
```

Expected status:

```text
Directory 5000: ALIVE
Directory 5010: ALIVE
Directory 5020: ALIVE
NA: ALIVE
EU: ALIVE
ASIA: ALIVE
Total OIDs: 300
```

---

## 12. PyCharm Run Configurations

Create these Python Run Configurations.

| Configuration name | Script path | Parameters |
|---|---|---|
| `directory_5000` | `directory_server.py` | `5000` |
| `directory_5010` | `directory_server.py` | `5010` |
| `directory_5020` | `directory_server.py` | `5020` |
| `node_na` | `regional_node.py` | `NA 5001` |
| `node_eu` | `regional_node.py` | `EU 5002` |
| `node_asia` | `regional_node.py` | `ASIA 5003` |
| `demo_ui` | `demo_ui.py` | empty |

Recommended interpreter:

```text
C:\BT CSDLPT\Đồ án cuối kì CTDLPT\distributed-social-profile\.venv\Scripts\python.exe
```

Working directory for all configurations:

```text
C:\BT CSDLPT\Đồ án cuối kì CTDLPT\distributed-social-profile
```

Run order:

```text
1. directory_5000
2. directory_5010
3. directory_5020
4. node_na
5. node_eu
6. node_asia
7. demo_ui
```

---

## 13. API Endpoints

### 13.1. Directory Servers - ports 5000, 5010, 5020

| Method | Endpoint | Description |
|---|---|---|
| GET | `/` | Service information |
| GET | `/health` | Check whether Directory Server process is alive |
| GET | `/test-db` | Test MySQL connection and count Directory rows |
| GET | `/lookup/<oid>` | Find current region of an OID |
| GET | `/all` | Return all `OID -> Region` mappings |
| POST | `/register` | Register a new OID and region |
| PUT | `/update` | Update current region of an OID |

### 13.2. Regional Nodes - ports 5001, 5002, 5003

| Method | Endpoint | Description |
|---|---|---|
| GET | `/health` | Check node and its DB connection |
| GET | `/user/<oid>` | Get a user object from the current regional node |
| POST | `/user` | Create or receive a moved user object |
| DELETE | `/user/<oid>` | Delete a user object from the current regional node |

### 13.3. Demo UI - port 8000

| Method | Endpoint | Description |
|---|---|---|
| GET | `/` | Main web demo interface |
| GET | `/api/state` | Get health and Directory preview |
| POST | `/api/query` | Query user by OID |
| POST | `/api/move` | Move user to another region |
| POST | `/api/create-user` | Manually create a new User object |
| POST | `/api/generate-data` | Regenerate sample data |
| POST | `/api/kill-node` | Kill selected service |
| POST | `/api/start-node` | Restart selected service |

---

## 14. Main Features

### 14.1. Query User by OID

Flow:

```text
1. Client enters OID.
2. Demo UI asks Directory replica for current region.
3. Directory returns NA/EU/ASIA.
4. Demo UI calls the corresponding Regional Node.
5. Regional Node returns the User object.
```

This proves **location transparency** because the client only needs the OID.

### 14.2. Move User Between Regions

Safe move order:

```text
1. Lookup current region by OID.
2. Fetch user object from old region.
3. Insert same OID into new region.
4. Update Directory: OID -> new region.
5. Delete old copy from old region.
```

If Directory update fails after inserting the new copy, the system rolls back by deleting the new copy.

### 14.3. Create User Object Manually

Flow:

```text
1. User enters or generates an OID.
2. System checks Directory to detect duplicate OID.
3. If OID exists, creation is rejected.
4. If OID is new, object is inserted into selected Regional Node.
5. Directory registers OID -> Region.
6. The new object becomes queryable by OID.
```

### 14.4. Directory Server Failure

If `Directory 5000` is killed:

```text
1. Demo UI/client tries Directory 5000 first.
2. Since 5000 is down, it automatically tries 5010.
3. If 5010 is also down, it tries 5020.
4. Query/move still works if at least one Directory replica is alive.
```

If all Directory replicas are down:

```text
The system cannot lookup OID -> Region and returns a clear error.
```

### 14.5. Regional Node Failure

If a Regional Node is killed:

```text
1. Directory can still locate the OID.
2. Demo UI tries to fetch from the target regional node.
3. If the node is down, the system retries and then reports a clear error.
4. Other regions remain available.
```

---

## 15. Demo Script for Final Video

### Part 1: Start all services

Show these running services:

```text
Directory 5000
Directory 5010
Directory 5020
Node NA 5001
Node EU 5002
Node ASIA 5003
Demo UI 8000
```

### Part 2: System Health

Open:

```text
http://127.0.0.1:8000
```

Click **Refresh** and show all services are `ALIVE`.

### Part 3: Normal Query

1. Select or type an OID.
2. Click **Query User**.
3. Show execution steps:
   ```text
   Client receives OID -> Directory mapping -> Regional Node returned object
   ```
4. Explain that the client only knows the OID.

### Part 4: Move User

1. Select an OID.
2. Observe current region.
3. Choose a different target region.
4. Click **Move User**.
5. Show that the same OID is returned after move.

### Part 5: Manual Create and Duplicate OID

1. Click **Generate UUID**.
2. Enter username, bio, region, interests.
3. Click **Create User Object**.
4. Show Directory count increases.
5. Reuse the same OID.
6. Show duplicate OID error.

### Part 6: Directory 5000 Failure

1. Select `Directory 5000`.
2. Click **Kill Selected Service**.
3. Click **Refresh**.
4. Show `Directory 5000 = DOWN`, while `5010` or `5020` is still `ALIVE`.
5. Query any OID.
6. Explain fallback:
   ```text
   5000 failed -> 5010/5020 handled lookup
   ```

### Part 7: Node Failure

1. Select `Node EU`.
2. Click **Kill Selected Service**.
3. Query an OID located in EU.
4. Show controlled error.
5. Restart Node EU.
6. Query again and show recovery.

---

## 16. Troubleshooting

### 16.1. Directory preview is empty but Directory Server is ALIVE

Check if MySQL Directory DB is running:

```powershell
netstat -ano | findstr :3310
```

If port `3310` is down:

```powershell
docker compose up -d
```


### 16.2. Kill Directory 5000 also kills database

Do not kill the Docker proxy PID shown by `netstat`, because Docker may own multiple forwarded ports.

Correct way:

```text
Use the Demo UI Kill Selected Service for Flask services only.
Do not manually taskkill Docker proxy PID.
```

### 16.3. OID exists in Directory but user is not found in node

This means the Directory table and the regional node databases are not synchronized.

Recommended fix for this demo project:

```powershell
.\.venv\Scripts\python.exe generate_data.py
```

Then refresh the Demo UI with:

```text
Ctrl + F5
```

You can also verify manually in MySQL Workbench:

```sql
-- Directory DB, port 3310
USE directory_db;
SELECT *
FROM directory
WHERE oid = 'PASTE_OID_HERE';

-- Correct regional DB, for example ASIA on port 3313
USE node_asia_db;
SELECT *
FROM users
WHERE oid = 'PASTE_OID_HERE';
```


## 17. Known Limitations

| Limitation | Explanation |
|---|---|
| Directory DB is still centralized | Directory Server is replicated, but all replicas use the same MySQL `directory_db` on port `3310` |
| Database containers are on one physical machine | Multiple MySQL containers simulate multiple database servers for local demo |
| No full 2PC | Move uses a safe demo-level flow, not a complete distributed transaction protocol |
| No object replication across regional nodes | Each user has one active copy |
| No authentication | APIs are open for demonstration |
| No production service manager | Services are started manually through PyCharm/PowerShell |

Future improvements:

- Add MySQL replication for Directory DB.
- Deploy each MySQL server to a separate machine or VM.
- Add distributed transaction protocol such as 2PC.
- Add durable logs and recovery procedure.
- Add authentication and authorization.
- Add monitoring and automated service restart.

---

## 18. References

- Özsu, M. T., & Valduriez, P. (2020). *Principles of Distributed Database Systems* (4th ed.). Springer.
- Concepts: object identity, horizontal fragmentation, location transparency, directory-based lookup, migration, failure handling, and replica fallback.

---

## 19. Contact

**Student:** Võ Văn Hoàng  
**Student ID:** N23DCCN090  
**Course:** Distributed Database Systems  
**Lecturer:** Lê Hà Thanh
