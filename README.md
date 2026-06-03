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
| `interests` | JSON/string array | User interests |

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
| Serialization/Rehydration | User objects are stored in MySQL and returned as Python dictionaries/JSON responses when queried |
| Garbage collection | After successful move, the old inactive copy is deleted from the old node |
| Failure handling | Node failures are reported clearly; old copy is not deleted if target node is down |
| Duplicate OID protection | Manual user creation checks Directory before inserting a new object |

---

## 3. System Architecture

The system contains one Directory Server, three Regional Nodes, a terminal client, and a web Demo UI.

| Component | Port | Responsibility |
|---|---:|---|
| Directory Server | 5000 | Stores global mapping `OID -> Region` in MySQL table `directory` |
| Node NA | 5001 | Stores users whose current region is `NA` in MySQL table `users_na` |
| Node EU | 5002 | Stores users whose current region is `EU` in MySQL table `users_eu`; used as Node B in the main failure proof |
| Node ASIA | 5003 | Stores users whose current region is `ASIA` in MySQL table `users_asia` |
| Demo UI | 8000 | Web interface for query, move, create user object, kill/restart node, and failure proof |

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
| Reconstructability | The global user collection can be reconstructed by unioning `users_na`, `users_eu`, and `users_asia` |

---

## 5. Technology Stack

| Technology | Purpose |
|---|---|
| Python 3.10+ | Main programming language |
| Flask | REST API for Directory Server, Regional Nodes, and Demo UI |
| requests | HTTP communication from `client.py` and `demo_ui.py` backend |
| Faker | Fake social profile data generation |
| UUID | Global Object Identifier generation |
| MySQL | Persistent storage for Directory and Regional Nodes |
| mysql-connector-python | Python connector used to access MySQL |

---

## 6. MySQL Database Design

Database name:

```sql
distributed_social_profile
```

Tables:

| Table | Purpose |
|---|---|
| `directory` | Stores global mapping `OID -> Region` |
| `users_na` | Stores User objects in NA fragment |
| `users_eu` | Stores User objects in EU fragment |
| `users_asia` | Stores User objects in ASIA fragment |

Suggested schema:

```sql
CREATE DATABASE IF NOT EXISTS distributed_social_profile
CHARACTER SET utf8mb4
COLLATE utf8mb4_unicode_ci;

USE distributed_social_profile;

DROP TABLE IF EXISTS directory;
DROP TABLE IF EXISTS users_na;
DROP TABLE IF EXISTS users_eu;
DROP TABLE IF EXISTS users_asia;

CREATE TABLE directory (
    oid VARCHAR(36) PRIMARY KEY,
    region ENUM('NA', 'EU', 'ASIA') NOT NULL,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
);

CREATE TABLE users_na (
    oid VARCHAR(36) PRIMARY KEY,
    username VARCHAR(100) NOT NULL,
    bio TEXT,
    region ENUM('NA', 'EU', 'ASIA') NOT NULL,
    interests JSON,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
);

CREATE TABLE users_eu LIKE users_na;
CREATE TABLE users_asia LIKE users_na;
```

---

## 7. Folder Structure

```text
distributed-social-profile/
│
├── db.py                     # MySQL connection helper
├── schema.sql                # MySQL database/table creation script
├── directory_server.py       # Directory Server: OID -> Region mapping
├── regional_node.py          # Regional Node program used by NA, EU, and ASIA
├── generate_data.py          # Generates sample users and inserts them into MySQL
├── demo_ui.py                # Recommended web UI for final demo video
├── client.py                 # Backup terminal client: query, move, failure demo
├── requirements.txt          # Required Python libraries
├── README.md                 # Project running instructions
└── .gitignore                # Excludes .venv, __pycache__, IDE files, etc.
```

This version no longer depends on local JSON files such as `directory.json` or `node_NA.json`.

---

## 8. Installation

### Requirements

- Python 3.10 or newer
- pip
- MySQL Server
- MySQL Workbench, optional but recommended
- 5 terminals or 5 PyCharm run configurations

### Install dependencies

```bash
pip install -r requirements.txt
```

Recommended `requirements.txt`:

```txt
Flask==2.3.3
requests==2.31.0
Faker==20.1.0
mysql-connector-python==8.4.0
```

---

## 9. MySQL Setup

### Step 1: Create database and tables

Run `schema.sql` in MySQL Workbench, or run:

```bash
mysql -u root -p < schema.sql
```

### Step 2: Configure MySQL password

If your MySQL root password is `123456`, run in PowerShell:

```powershell
$env:MYSQL_PASSWORD="123456"
```

The project can also read MySQL configuration from environment variables:

| Variable | Example |
|---|---|
| `MYSQL_HOST` | `127.0.0.1` |
| `MYSQL_PORT` | `3306` |
| `MYSQL_USER` | `root` |
| `MYSQL_PASSWORD` | `123456` |
| `MYSQL_DATABASE` | `distributed_social_profile` |

If you run the project from PyCharm, add these variables in **Run/Debug Configurations → Environment variables**.

### Step 3: Test database connection

Start the Directory Server and open:

```text
http://127.0.0.1:5000/test-db
```

Expected result:

```json
{
  "status": "ok",
  "database": "distributed_social_profile",
  "directory_count": 300
}
```

---

## 10. How to Run the System

Run all commands in the project folder.

### Step 1: Generate sample data into MySQL

```bash
python generate_data.py
```

Expected result:

```text
Generated 300 users into MySQL
- NA: 100 users
- EU: 100 users
- ASIA: 100 users
```

This inserts:

```text
directory: 300 rows
users_na: 100 rows
users_eu: 100 rows
users_asia: 100 rows
```

### Step 2: Start the Directory Server

Terminal 1:

```bash
python directory_server.py
```

Expected URLs:

```text
http://127.0.0.1:5000/health
http://127.0.0.1:5000/test-db
http://127.0.0.1:5000/all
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
| Directory Mapping Preview | Show sample `OID -> Region` mappings from MySQL |
| Query User by OID | Retrieve User object using only OID |
| Move User to Another Region | Move object while keeping the same OID |
| Create User Object Manually | Create a new User object with duplicate OID checking |
| Kill Selected Node | Simulate Regional Node failure |
| Restart Selected Node | Restart a killed node |
| Generate 300 Users | Recreate sample data in MySQL |

### Optional: run the terminal client backup

`client.py` is kept as a backup terminal client. The final video should use `demo_ui.py` because it is easier to view and explain.

```bash
python client.py
```

---

## 11. PyCharm Run Order

When running in PyCharm, run these files in order:

```text
1. generate_data.py        -> runs once and exits
2. directory_server.py     -> keep running
3. regional_node.py NA 5001    -> keep running
4. regional_node.py EU 5002    -> keep running
5. regional_node.py ASIA 5003  -> keep running
6. demo_ui.py             -> keep running
```

For `regional_node.py`, create three run configurations:

| Configuration name | Script path | Script parameters |
|---|---|---|
| `node_NA` | `regional_node.py` | `NA 5001` |
| `node_EU` | `regional_node.py` | `EU 5002` |
| `node_ASIA` | `regional_node.py` | `ASIA 5003` |

---

## 12. API Endpoints

### Directory Server - Port 5000

| Method | Endpoint | Description |
|---|---|---|
| GET | `/health` | Check whether Directory Server is alive |
| GET | `/test-db` | Test MySQL connection and count Directory rows |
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

### Demo UI - Port 8000

| Method | Endpoint | Description |
|---|---|---|
| GET | `/` | Main web demo interface |
| GET | `/api/state` | Get health and Directory preview |
| POST | `/api/query` | Query user by OID |
| POST | `/api/move` | Move user to another region |
| POST | `/api/create-user` | Manually create a new User object |
| POST | `/api/generate-data` | Regenerate sample data in MySQL |
| POST | `/api/kill-node` | Kill selected regional node |
| POST | `/api/start-node` | Restart selected regional node |

---

## 13. Main Features

### 13.1. Query User by OID

The user only provides an `OID`. The system performs:

```text
Client/Demo UI -> Directory Server: lookup(OID)
Directory Server -> Client/Demo UI: Region
Client/Demo UI -> Regional Node: get user by OID
Regional Node -> Client/Demo UI: User object
```

This proves **location transparency** because the client does not need to know where the object is physically stored.

### 13.2. Move User Between Regions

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

### 13.3. Create User Object Manually

The Demo UI supports manual object creation.

Flow:

```text
1. User enters or generates an OID.
2. User enters username, bio, region, and interests.
3. System checks Directory Server to detect duplicate OID.
4. If OID already exists, the system rejects the request.
5. If OID is new, the user object is inserted into the chosen Regional Node.
6. Directory Server registers the mapping OID -> Region.
7. The new user can be queried by OID.
```

Duplicate OID case:

```text
If OID already exists in Directory:
- Do not insert a new object.
- Do not overwrite the old object.
- Return a clear Duplicate OID error.
```

### 13.4. Failure Handling

| Failure scenario | Expected result |
|---|---|
| Kill Node B / EU while querying a user in EU | UI/client retries and reports that EU is unavailable; system does not crash |
| Restart Node EU | Query works again using the same OID |
| Target node down during move | Insert into new node fails; Directory is not updated; old copy remains in old region |
| Directory inconsistency | Client may call the wrong node, proving the importance of correct OID mapping |
| MySQL connection failure | API returns a clear database connection error instead of silently crashing |

---

## 14. Final Video Proof Script - Demo UI

Demo videos are available here:

```text
https://drive.google.com/drive/folders/1b3EslPuIPdATtPhCZcRrSOGvladfWW7O?usp=sharing
```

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

1. In **Query User by OID**, choose or type an OID.
2. Click **Query User**.
3. Show Execution Steps: `Client receives OID -> Directory mapping -> Regional Node returned object`.
4. Explain that the client only needs OID.

### Part 4: Move user and prove OID invariance

1. In **Move User to Another Region**, choose or type an OID.
2. Read the current region shown by Directory.
3. Choose a different target region.
4. Click **Move User**.
5. Show that the same OID appears after move.

### Part 5: Create user object manually

1. Scroll to **Create User Object Manually**.
2. Click **Generate UUID** or enter a custom OID.
3. Enter username, bio, region, and interests.
4. Click **Create User Object**.
5. Show that `Total OIDs` increases by 1.
6. Copy the same OID and create again.
7. Show that the system reports a duplicate OID error.

### Part 6: Kill Node B / EU failure proof

1. Choose Node EU in the failure section.
2. Click **Kill Selected Node**.
3. Click **Refresh** and show EU becomes `DOWN`.
4. Query an OID located in EU.
5. Show controlled error instead of crash.
6. Click **Restart Selected Node** and show EU becomes `ALIVE` again.

### Part 7: Target node down during move

1. Select a user currently in NA.
2. Kill Node EU.
3. Try to move the NA user to EU.
4. Show that move fails because target node is down.
5. Explain that old copy remains in NA and Directory is not updated.

---

## 15. Success Metrics

| Metric | Measurement |
|---|---|
| Lookup time | Time from client request to returned user object |
| Move time | Time for copying object, updating Directory, and deleting old copy |
| Correctness after move | Querying the same OID after move must return the same user identity |
| Create correctness | Creating a new user increases Directory count and rejects duplicate OID |
| Failure behavior | UI/client must not crash when a Regional Node is killed |

Expected correctness result:

```text
OID before move == OID after move
```

Expected duplicate OID result:

```text
Duplicate OID is rejected and old object is not overwritten.
```

---

## 16. Known Limitations

| Limitation | Explanation |
|---|---|
| Centralized Directory Server | Directory is a single point of failure |
| Local MySQL simulation | The project uses one local MySQL server with separate tables to simulate regional storage |
| No full 2PC | Move is a safe demo-level migration flow, not a complete distributed transaction protocol |
| No replication | Each user has one active copy; if the node is down, that user is temporarily unavailable |
| No authentication | APIs are open for demonstration purposes |

Future improvements:

- Replicate Directory Server.
- Use separate MySQL instances for NA, EU, and ASIA instead of separate tables.
- Add logging/recovery.
- Implement a real distributed commit protocol such as 2PC.
- Add authentication and access control.
- Add indexes, backup, and restore strategy for production deployment.

---

## 17. References

- Özsu, M. T., & Valduriez, P. (2020). *Principles of Distributed Database Systems* (4th ed.). Springer.
- Relevant theory: object identity, logical OID, horizontal fragmentation, location transparency, network cost, serialization/rehydration, garbage collection, and failure handling.

---

## 18. Contact

**Student:** Võ Văn Hoàng  
**Student ID:** N23DCCN090  
**Course:** Distributed Database Systems  
**Lecturer:** Lê Hà Thanh
